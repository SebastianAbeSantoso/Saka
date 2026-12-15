import io
import json
import os
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

from saka import browser_login, cli, saved_session
from saka.config import Config
from saka.sso import SafeSession
from test_saka import FakeSession, fx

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

    def test_presensi_is_checked_before_elearning(self):
        events = []
        cfg = Config(delay=0)
        with patch.object(
            cli.presensi,
            "fetch_presensi",
            side_effect=lambda *args, **kwargs: events.append("presensi") or [],
        ), patch.object(
            cli.moodle,
            "scan_all",
            side_effect=lambda *args, **kwargs: events.append("elearning") or [],
        ):
            results, errors = cli.collect(
                cfg, SafeSession(), lambda _: None, datetime.now(cfg.tz), saved_signin=True
            )

        self.assertEqual(events, ["presensi", "elearning"])
        self.assertEqual(list(results), ["presensi", "elearning-courses"])
        self.assertEqual(errors, [])


class LoginSubmission(unittest.TestCase):
    def test_prefill_submits_after_filling_credentials(self):
        events = []
        username = Mock()
        username.fill.side_effect = lambda value: events.append(("username", value))
        password = Mock()
        password.fill.side_effect = lambda value: events.append(("password", value))
        submit = Mock()
        submit.click.side_effect = lambda: events.append(("submit",))
        page = Mock(url=LOGIN)
        page.locator.side_effect = [username, password, submit]

        browser_login._prefill(page, "student", "example", Mock())

        self.assertEqual(events, [
            ("username", "student"),
            ("password", "example"),
            ("submit",),
        ])

    def test_automatic_login_submits_before_waiting_for_redirect(self):
        events = []
        username = Mock()
        username.fill.side_effect = lambda value: events.append("username")
        password = Mock()
        password.fill.side_effect = lambda value: events.append("password")
        submit = Mock()
        submit.click.side_effect = lambda: events.append("submit")
        page = Mock(url=LOGIN)
        page.locator.side_effect = [username, password, submit]
        page.wait_for_url.side_effect = lambda *args, **kwargs: self.assertEqual(
            events, ["username", "password", "submit"]
        )

        browser_login._sign_in_page(
            page, MOODLE + "/auth/saml2/login.php", "student", "example"
        )

        submit.click.assert_called_once_with()

    def test_browser_login_checks_portal_before_elearning(self):
        start_url = MOODLE + "/auth/saml2/login.php"
        portal_url = PORTAL + "/saml/initLogin"
        page = Mock(url=LOGIN)
        ctx = Mock()
        ctx.pages = [page]
        page.context = ctx
        username = Mock()
        password = Mock()
        submit = Mock()
        page.locator.side_effect = [username, password, submit]
        submit.click.side_effect = lambda: setattr(page, "url", PORTAL + "/Presensi/")
        page.goto.side_effect = lambda url: setattr(
            page, "url", LOGIN if url == portal_url else MOODLE + "/my/"
        )
        page.evaluate.return_value = "test-agent"

        playwright_module = types.ModuleType("playwright")
        playwright_api = types.ModuleType("playwright.sync_api")
        playwright_context = MagicMock()
        playwright_context.__enter__.return_value = Mock()
        playwright_api.sync_playwright = Mock(return_value=playwright_context)
        playwright_module.sync_api = playwright_api

        with patch.dict(sys.modules, {
            "playwright": playwright_module,
            "playwright.sync_api": playwright_api,
        }), patch.object(browser_login, "_launch", return_value=ctx), patch.object(
            browser_login, "save_browser_cookies", return_value=2
        ) as save:
            result = browser_login.browser_login(
                start_url,
                "elearning.ulm.ac.id",
                portal_url,
                "portalakademik-mhs.ulm.ac.id",
                Path("session.json"),
                Path("profile"),
                log=Mock(),
                username="student",
                password="example",
            )

        self.assertEqual(result, 2)
        self.assertEqual(
            [call.args[0] for call in page.goto.call_args_list],
            [portal_url, start_url],
        )
        save.assert_called_once()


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
