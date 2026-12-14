"""Dashboard and automation tests. All outbound actions are mocked."""
import json
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dashboard as d
from ulm_checker import automation as auto, cli


class DashboardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = self.root / ".env"
        self.folder = self.root / "state"
        self.cfg = cli.Config()
        self.now = datetime(2026, 12, 15, 11, 30, tzinfo=self.cfg.tz)
        self.hook = "https://discord.com/api/webhooks/123/test-secret"
        for ctx in (patch.object(d, "ROOT", self.root), patch.object(d, "ENV", self.env),
                    patch.dict("os.environ", {}, clear=True)):
            ctx.start()
            self.addCleanup(ctx.stop)
        self.app = d.App()

    def test_schedule(self):
        prefs = {**auto.DEFAULTS, "schedule": True, "weekdays": True, "interval": 30}
        fast = {**prefs, "CHECK_PRESENSI": True, "presensi_interval": 5}
        self.assertEqual(d.next_job(self.now, fast), (self.now + timedelta(minutes=5), "presensi"))
        self.assertEqual(d.next_job(self.now.replace(minute=58), fast)[1], "check")
        self.assertIsNone(d.next_run(self.now, auto.DEFAULTS))
        self.assertEqual(d.next_run(self.now, prefs), self.now + timedelta(minutes=30))
        friday = self.now.replace(day=18, hour=21)
        self.assertEqual(d.next_run(friday, prefs), friday.replace(day=21, hour=7, minute=0))

    def test_settings(self):
        self.env.write_text("# Keep this\nREQUEST_DELAY=1.2\n")
        d.save_settings(dict(SIMARI_PASSWORD="p # abc", SIMARI_USERNAME="student", interval=30,
                             DISCORD_WEBHOOK_URL=self.hook, discord=True, NOTIFY=True), self.folder)
        cfg = d.load_config(self.env)
        self.assertEqual(cfg.password, "p # abc")
        self.assertTrue(cfg.notify)
        self.assertEqual(cfg.delay, 1.2)
        report = json.dumps(self.app.report())
        self.assertNotIn("p # abc", report)
        self.assertNotIn(self.hook, report)
        self.assertEqual(auto.preferences(self.folder)["interval"], 30)
        d.save_settings(dict(SIMARI_PASSWORD=None), self.folder)
        self.assertFalse(d.load_config(self.env).password)

    def test_invalid(self):
        for obj in [dict(interval=1), dict(SIMARI_PASSWORD="x\nNOTIFY=1"),
                    dict(start=12, stop=9), dict(DISCORD_WEBHOOK_URL="https://discord.com.example.com/"),
                    dict(CHECK_PRESENSI=False, CHECK_ELEARNING=False), dict(discord=True)]:
            with self.assertRaises(ValueError):
                d.save_settings(obj, self.folder)
        self.assertFalse(self.env.exists())

    def test_busy_and_auth_pause(self):
        d.save_settings(dict(schedule=True, start=0, stop=24, ELEARNING_ICAL_URL="https://elearning.ulm.ac.id/cal"), self.folder)
        self.app.due = self.now.replace(year=2000)
        self.app.busy = "login"
        with patch.object(self.app, "start") as start:
            self.app.tick()
            start.assert_not_called()
            self.app.busy = ""
            self.app.due = self.now.replace(year=2000)
            self.app.paused = True
            self.app.tick()
            start.assert_called_once_with("calendar")

    @patch("ulm_checker.automation.requests.post")
    @patch("ulm_checker.automation.webbrowser.open", return_value=True)
    def test_queue_retry_and_dedup(self, browser, post):
        d.save_settings(dict(open_portal=True, discord=True, DISCORD_WEBHOOK_URL=self.hook), self.folder)
        sample = cli.demo_results(self.cfg, self.now, True)
        compared = {k: (None, None, v[1], v[0]) for k, v in sample.items()}
        errors = []
        post.return_value.status_code = 429
        auto.dispatch(compared, self.cfg, self.now, self.folder, self.env, errors)
        self.assertTrue(errors)
        self.assertIn("Presensi open", post.call_args.kwargs["json"]["content"])
        self.assertEqual(post.call_args.kwargs["json"]["allowed_mentions"], {"parse": []})
        post.return_value.status_code = 200
        for _ in range(2):
            auto.dispatch(compared, self.cfg, self.now, self.folder, self.env, [])
        self.assertEqual(post.call_count, 2)
        browser.assert_called_once_with(auto.PORTAL)
        self.assertFalse(auto.read(self.folder / "actions.json", {})["pending"])

    def start_server(self):
        server = d.ThreadingHTTPServer(("127.0.0.1", 0), d.Handler)
        server.host = "127.0.0.1:" + str(server.server_port)
        server.key = "test-only"
        server.app = self.app
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = "http://" + server.host
        return url, server.key

    def test_clear_schedule(self):
        url, key = self.start_server()
        headers = {"Origin": url, "X-Local-Key": key}
        def post(action, **options):
            return requests.post(url + "/api", headers=headers, timeout=3,
                                 json={"action": action, "options": options})

        self.assertTrue(post("save", schedule=True, interval=30, presensi_interval=5,
                             weekdays=True, days=[1], restrict_hours=True,
                             windows=[[480, 600]], deadlines=False, NOTIFY=True).ok)
        self.assertIsNotNone(self.app.due)
        self.assertTrue(post("save", schedule=False).ok)
        self.assertIsNone(self.app.due)
        self.assertEqual(auto.preferences(self.folder)["days"], [1])
        self.assertTrue(post("save", schedule=True).ok)
        self.app.busy = "check"
        self.assertEqual(post("clearSchedule").status_code, 400)
        self.assertIsNotNone(self.app.due)
        self.app.busy = ""
        self.assertTrue(post("clearSchedule").ok)
        self.assertIsNone(self.app.due)
        report = d.App().report()
        self.assertIsNone(report["due"])
        prefs = report["prefs"]
        for field in ("schedule", "interval", "presensi_interval", "days", "weekdays", "windows"):
            self.assertEqual(prefs[field], auto.DEFAULTS[field])
        self.assertFalse(prefs["restrict_hours"])
        self.assertFalse(prefs["deadlines"])
        self.assertTrue(prefs["NOTIFY"])

    def test_local_access(self):
        url, valid_key = self.start_server()
        for origin, key, status in [(url, "", 403), ("https://example.org", valid_key, 403),
                                    (url, valid_key, 200)]:
            response = requests.post(url + "/api", json={"action": "demo"}, timeout=3,
                                     headers={"Origin": origin, "X-Local-Key": key})
            self.assertEqual(response.status_code, status)
        self.assertTrue(response.json()["meetings"])
        html = requests.get(url + "/", timeout=3).text
        self.assertIn('src="/app.js"', html)
        self.assertNotIn("data:image/jpeg;base64,", html)
        self.assertEqual(requests.get(url + "/local-art/other.jpg", timeout=3).status_code, 404)
        self.assertEqual(requests.get(url + "/.env", timeout=3).status_code, 404)
        self.assertFalse((self.folder / "presensi.json").exists())
