"""No requests to ULM. The browser test uses a synthetic attendance table."""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dashboard as d
from ulm_checker import automation as auto, checkin, cli


class CustomSchedules(unittest.TestCase):
    def test_multiple_and_week_rollover(self):
        now = datetime(2026, 12, 15, 10, 10)
        p = dict(auto.DEFAULTS, schedule=True, windows=[[480, 610], [785, 900]],
                 weekdays=True, days=[now.weekday()], interval=30)
        self.assertEqual(d.next_run(now, p), now.replace(hour=13, minute=5))
        self.assertEqual(d.next_run(now.replace(hour=15), p),
                         now.replace(hour=8, minute=0) + timedelta(days=7))
        p["restrict_hours"] = False
        self.assertEqual(d.next_run(now, p), now.replace(minute=30))
        p["weekdays"] = False
        self.assertEqual(d.next_run(now.replace(hour=23, minute=59), p), datetime(2026,12,16))

    def test_invalid_ranges_and_legacy(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(d, "ENV", Path(tmp) / ".env"):
            folder = Path(tmp)
            auto.write(folder / "automation.json", dict(start=9, stop=20, weekdays=True))
            self.assertEqual(auto.preferences(folder)["windows"], [[540, 1200]])
            for obj in [dict(days=[]), dict(days=[7]), dict(windows=[[0,50],[49,60]]),
                        dict(windows=[[7,7]]), dict(windows=[[-1,50]]), dict(windows=[[120,50]])]:
                with self.assertRaises(ValueError):
                    d.save_settings(obj, folder)


class CheckIn(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.cfg = cli.Config()
        self.now = datetime.now(self.cfg.tz)
        self.key = "presensi:1234:1015"
        self.r = dict(course="Class One", class_id="1234", meeting="Pertemuan 15",
                      opens=(self.now-timedelta(minutes=5)).isoformat(),
                      closes=(self.now+timedelta(minutes=25)).isoformat(),
                      window="open", status="Tanpa Keterangan", self_service=True, can_fill=True)
        self.results = {"presensi": ({self.key:self.r}, "one class", set())}
        self.errors = []
        self.session = Mock()
        self.session.get.return_value.json.return_value = dict(data=[dict(kode_pertemuan="1015",
            no_pertemuan=15, keterangan="Hadir")])

    def enable(self):
        auto.write(self.folder / "automation.json", {"auto_hadir": True})
        checkin.permit(self.folder, self.key, self.r, self.now)

    def attempt(self):
        checkin.attempt(self.results, self.session, self.cfg, self.folder, self.errors, lambda _:None)

    @patch.object(checkin, "browser_submit")
    def test_explicit_permission_and_fresh_status(self, click):
        self.attempt()
        click.assert_not_called()
        self.enable()
        self.r["can_fill"] = False
        self.attempt()
        click.assert_not_called()
        self.r["can_fill"] = True
        self.attempt()
        self.attempt()
        click.assert_called_once()
        self.assertEqual(self.results["presensi"][0][self.key]["status"], "Hadir")
        self.assertIn("verified",self.results["presensi"][1])

    @patch.object(checkin, "browser_submit", side_effect=RuntimeError("no button"))
    def test_no_retries(self, click):
        self.enable()
        self.attempt()
        self.attempt()
        click.assert_called_once()
        self.assertIn("unverified", self.errors[0])
        self.assertEqual(self.r["status"], "Tanpa Keterangan")
        with self.assertRaises(ValueError):
            checkin.permit(self.folder, self.key, self.r, self.now)

    @patch.object(checkin, "browser_submit")
    def test_wrong_window_or_status(self, click):
        self.enable()
        for field, value in [("status","Sakit"),("self_service",False),("course","Different"),
                             ("closes", (self.now - timedelta(minutes=1)).isoformat())]:
            old = self.r[field]
            self.r[field] = value
            self.attempt()
            self.r[field] = old
        click.assert_not_called()

    @unittest.skipUnless(os.getenv("TEST_CHROMIUM"), "Optional Chromium test")
    def test_synthetic_button(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ["TEST_CHROMIUM"])
            page = browser.new_page()
            html = """<table><tr data-id-kelas="1234" data-kode-pertemuan="1015">
            <td>Class One</td><td>Pertemuan 15</td><td>
            <button onclick="this.textContent='Recorded'">Saya Hadir</button></td></tr></table>"""
            page.route("**/*", lambda route:route.fulfill(content_type="text/html",body=html))
            checkin._click(page,self.key,self.r)
            self.assertEqual(page.locator("button").inner_text(), "Recorded")
            page.set_content('<button>Isi Presensi</button><input name="kode" value="private123"><p>private123</p>')
            diagnostic = checkin.inspect_controls(page)
            self.assertIn("isi presensi", diagnostic)
            self.assertIn("kode", diagnostic)
            self.assertNotIn("private123", diagnostic)
            browser.close()
