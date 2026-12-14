"""Offline checks for the CLI and SIMARI's browser form."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from ulm_checker import browser_login, cli, saved_session
from ulm_checker.config import Config
from ulm_checker.sso import SafeSession
from test_checker import FakeSession, fx

MOODLE = "https://elearning.ulm.ac.id"
PORTAL = "https://portalakademik-mhs.ulm.ac.id"
LOGIN = "https://simari.ulm.ac.id/login/module.php/core/loginuserpass.php"


class AutomaticLogin(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = Config(username="student", password="private-example", delay=0,
                          state_dir=str(self.root), log_dir=str(self.root / "logs"),
                          ical_url="https://calendar.invalid/feed")
        self.http = FakeSession({
            ("GET", MOODLE + "/lib/ajax/service-nologin.php"): "[]",
            ("GET", MOODLE + "/auth/"): fx("simari_login_recaptcha_v3.html"),
            ("GET", self.cfg.ical_url): fx("moodle_calendar.ics"),
            ("GET", PORTAL + "/saml/"): fx("simari_login_recaptcha_v3.html"),
            ("GET", PORTAL + "/Presensi/krsGrid"): fx("krs_grid.json"),
            ("GET", PORTAL + "/Presensi/presensiGrid/"): fx("presensi_grid.json"),
        })

    def run_check(self, *args):
        sess = SafeSession()
        sess.get = self.http.get
        out = io.StringIO()
        with patch.object(cli, "SafeSession", return_value=sess), redirect_stdout(out), \
                patch.object(cli, "load_config", return_value=self.cfg):
            cli.main(["--json", *args])
        return json.loads(out.getvalue())

    def test_single_failure_and_calendar(self):
        with patch.object(browser_login, "automatic_login", side_effect=RuntimeError(self.cfg.password)) as login:
            report = self.run_check()
        login.assert_called_once()
        self.assertIn("elearning-calendar", report["areas"])
        self.assertEqual(len(report["errors"]), 2)
        self.assertTrue(all("--login" in e for e in report["errors"]))
        self.assertNotIn(self.cfg.password, str(report) + Path(report["log"]).read_text())

    def test_new_login_then_saved_session(self):
        def renew(url, username, password, path, log):
            self.assertEqual(url, PORTAL + "/saml/initLogin")
            saved_session.save_browser_cookies(path, [
                dict(name="sid", value="new", domain="portalakademik-mhs.ulm.ac.id")], "Test")
            self.http.routes["GET", PORTAL + "/saml/"] = "<html>in</html>"
        with patch.object(browser_login, "automatic_login", side_effect=renew) as login:
            for _ in range(2):
                report = self.run_check("--only", "presensi")
                self.assertEqual(report["errors"], [])
                self.assertIn("presensi", report["areas"])
        login.assert_called_once()
        self.assertEqual(json.loads((self.root / "session.json").read_text())["cookies"][0]["value"], "new")

    def test_calendar_only(self):
        self.cfg.elearning_source = "calendar"
        with patch.object(browser_login, "automatic_login") as login:
            self.assertEqual(self.run_check("--only", "elearning")["errors"], [])
            login.assert_not_called()


@unittest.skipUnless(os.getenv("TEST_CHROMIUM"), "optional system Chromium smoke test")
class BrowserForm(unittest.TestCase):
    def test_local_form_and_foreign_action(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("TEST_CHROMIUM"))
            page = browser.new_page()
            start = MOODLE + "/auth/saml2/login.php"
            html = fx("simari_login_recaptcha_v3.html")
            posts = []

            def respond(route):
                req = route.request
                if req.url == start:
                    route.fulfill(content_type="text/html", body=f"<script>location.href='{LOGIN}'</script>")
                elif req.url == LOGIN and req.method == "GET":
                    route.fulfill(content_type="text/html", body=html)
                elif req.url == LOGIN and req.method == "POST":
                    posts.append(req.post_data)
                    route.fulfill(content_type="text/html", body=f"<script>location.href='{MOODLE}/my/'</script>")
                elif req.url == MOODLE + "/my/":
                    route.fulfill(content_type="text/html", body="Dashboard")
                else:
                    route.abort()

            page.route("**/*", respond)
            browser_login._sign_in_page(page, start, "student", "example")
            self.assertEqual(len(posts), 1)
            self.assertIn("username=student&password=example", posts[0])
            html = html.replace('action="/login/', 'action="https://invalid.example/login/')
            with self.assertRaises(ValueError):
                browser_login._sign_in_page(page, start, "student", "example")
            self.assertEqual(page.locator('[name=password]').input_value(), "")
            browser.close()
