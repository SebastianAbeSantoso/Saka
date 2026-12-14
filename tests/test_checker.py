"""Offline tests: sample pages and mocked responses, no network, no login.
Run with:  python -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ulm_checker import browser_login, cli, courses, elearning, presensi, saved_session  # noqa: E402
from ulm_checker.tracker import Store, diff  # noqa: E402
from ulm_checker.config import Config, load_config, load_dotenv  # noqa: E402
from ulm_checker.sso import (CaptchaRequired, LoginFailed, SafeSession, UnsafeRequest,  # noqa: E402
                             fill_login_form, find_login_form, find_saml_form, parse_forms, sso_login)

FIX = ROOT / "tests" / "fixtures"
WITA = timezone(timedelta(hours=8), "WITA")


def fx(name):
    return (FIX / name).read_text(encoding="utf-8")


# ------------------------------------------------------------------ fake HTTP

class FakeResp:
    def __init__(self, url, text="", status=200):
        self.url, self.text, self.status_code = url, text, status

    def json(self):
        return json.loads(self.text)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeSession:
    """Routes by (method, url-prefix). Records every call."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []
        self.headers = {}

    def _route(self, method, url, **kw):
        self.calls.append((method, url, kw.get("data") or kw.get("json")))
        for (m, prefix), handler in self.routes.items():
            if m == method and url.startswith(prefix):
                return handler(url, kw) if callable(handler) else FakeResp(url, handler)
        raise AssertionError(f"unexpected {method} {url}")

    def get(self, url, **kw):
        return self._route("GET", url, **kw)

    def post(self, url, **kw):
        return self._route("POST", url, **kw)


# ------------------------------------------------------------------ tests

class TestEnv(unittest.TestCase):
    def test_dotenv(self):
        with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False, encoding="utf-8") as f:
            f.write('# comment\nSIMARI_USERNAME=sample_user\nSIMARI_PASSWORD="p@ss #1"\n'
                    "export LOOKAHEAD_DAYS=7  # a week\nNOTIFY=yes\nELEARNING_ICAL_URL=\n")
        try:
            vals = load_dotenv(f.name)
            self.assertEqual(vals["SIMARI_PASSWORD"], "p@ss #1")
            self.assertEqual(vals["LOOKAHEAD_DAYS"], "7")
            cfg = load_config(f.name)
            self.assertEqual(cfg.lookahead_days, 7)
            self.assertTrue(cfg.notify)
            self.assertTrue(cfg.has_login)
            self.assertEqual(cfg.ical_url, "")
        finally:
            os.unlink(f.name)

    @unittest.skipUnless((ROOT / ".env.example").exists(), "Optional local template")
    def test_env_example_has_no_values_for_secrets(self):
        vals = load_dotenv(ROOT / ".env.example")
        self.assertEqual(vals.get("SIMARI_USERNAME"), "")
        self.assertEqual(vals.get("SIMARI_PASSWORD"), "")


class TestForms(unittest.TestCase):
    def test_login_form_found_and_filled(self):
        form = find_login_form(fx("simari_login.html"))
        self.assertIsNotNone(form)
        self.assertEqual(form.action, "/site/login")
        data = fill_login_form(form, "user1", "secret")
        self.assertEqual(data["LoginForm[username]"], "user1")
        self.assertEqual(data["LoginForm[password]"], "secret")
        self.assertEqual(data["_csrf"], "abc123csrf")
        self.assertEqual(data["LoginForm[rememberMe]"], "0")  # unticked box isn't sent
        self.assertNotIn("q", data)  # the search form is a different form

    def test_captcha_detected(self):
        _, markers = parse_forms(fx("simari_login_captcha.html"))
        self.assertTrue(markers)
        _, markers = parse_forms(fx("simari_login.html"))
        self.assertFalse(markers)

    def test_saml_form(self):
        form = find_saml_form(fx("saml_autopost.html"))
        self.assertIn("SAMLResponse", form.names())
        self.assertIsNone(find_saml_form(fx("simari_login.html")))


class TestSafety(unittest.TestCase):
    def test_marking_attendance_is_blocked(self):
        s = SafeSession(session=FakeSession({}))
        for bad in ("https://portalakademik-mhs.ulm.ac.id/Presensi/buat_presensi",
                    "https://elearning.ulm.ac.id/mod/assign/view.php?id=1&action=editsubmission",
                    "https://elearning.ulm.ac.id/mod/quiz/startattempt.php?cmid=1",
                    "https://simari.ulm.ac.id/site/logout"):
            with self.assertRaises(UnsafeRequest):
                s.get(bad)
        with self.assertRaises(UnsafeRequest):
            s.post_saml("https://portalakademik-mhs.ulm.ac.id/Presensi/buat_presensi", {"SAMLResponse": "x"})
        with self.assertRaises(UnsafeRequest):
            s.post_saml("https://x.ulm.ac.id/anything", {"kode_presensi": "1"})
        with self.assertRaises(UnsafeRequest):
            s.post_ajax_readonly("https://elearning.ulm.ac.id/lib/ajax/service.php",
                                 [{"methodname": "mod_assign_submit_for_grading"}])

    def test_no_post_besides_login_and_saml_in_full_run(self):
        """Simulate the whole presensi flow and check every POST it makes."""
        portal = "https://portalakademik-mhs.ulm.ac.id"
        simari = "https://simari.ulm.ac.id"
        state = {"logged_in": False}

        def init_login(url, kw):
            if state["logged_in"]:
                return FakeResp(url, fx("saml_autopost.html"))
            return FakeResp(f"{simari}/site/login", fx("simari_login.html"))

        def do_login(url, kw):
            ok = kw["data"]["LoginForm[username]"] == "u" and kw["data"]["LoginForm[password]"] == "p"
            if not ok:
                return FakeResp(url, fx("simari_login_error.html"))
            state["logged_in"] = True
            return FakeResp(url, fx("saml_autopost.html"))

        fake = FakeSession({
            ("GET", f"{portal}/saml/initLogin"): init_login,
            ("POST", f"{simari}/site/login"): do_login,
            ("POST", f"{portal}/saml/acs"): "<html>Profile</html>",
            ("GET", f"{portal}/Presensi/krsGrid"): fx("krs_grid.json"),
            ("GET", f"{portal}/Presensi/presensiGrid/"): fx("presensi_grid.json"),
        })
        items = presensi.fetch_presensi(SafeSession(session=fake), portal, "u", "p", WITA)
        self.assertEqual(len(items), 6)
        posts = [c for c in fake.calls if c[0] == "POST"]
        self.assertEqual([p[1] for p in posts], [f"{simari}/site/login", f"{portal}/saml/acs"])
        self.assertFalse(any("buat_presensi" in c[1] for c in fake.calls))

        # wrong password gives a clear error
        state["logged_in"] = False
        with self.assertRaises(LoginFailed) as cm:
            presensi.fetch_presensi(SafeSession(session=fake), portal, "u", "wrong", WITA)
        self.assertIn("Incorrect username or password", str(cm.exception))

    def test_idp_home_after_login_goes_back_to_app(self):
        simari, app = "https://simari.ulm.ac.id", "https://portalakademik-mhs.ulm.ac.id"
        st = {"in": False}

        def start(url, kw):
            if st["in"]:
                return FakeResp(url, fx("saml_autopost.html"))
            return FakeResp(f"{simari}/site/login", fx("simari_login.html"))

        def login(url, kw):
            st["in"] = True
            return FakeResp(f"{simari}/site/home", "<html>SIMARI home</html>")

        fake = FakeSession({("GET", f"{app}/saml/initLogin"): start, ("POST", f"{simari}/site/login"): login,
                            ("POST", f"{app}/saml/acs"): lambda u, k: FakeResp(f"{app}/Profile", "ok")})
        resp = sso_login(SafeSession(session=fake), f"{app}/saml/initLogin", "u", "p")
        self.assertEqual(resp.url, f"{app}/Profile")

    def test_html_instead_of_json(self):
        portal = "https://portalakademik-mhs.ulm.ac.id"
        fake = FakeSession({("GET", f"{portal}/saml/initLogin"): "<html>in</html>",
                            ("GET", f"{portal}/Presensi/krsGrid"): "<html>login again</html>"})
        with self.assertRaises(RuntimeError) as cm:
            presensi.fetch_presensi(SafeSession(session=fake), portal, "u", "p", WITA)
        self.assertIn("web page instead", str(cm.exception))

    def test_captcha_stops_login(self):
        fake = FakeSession({("GET", "https://a/start"): lambda u, k: FakeResp("https://simari/login",
                                                                               fx("simari_login_captcha.html"))})
        with self.assertRaises(CaptchaRequired):
            sso_login(SafeSession(session=fake), "https://a/start", "u", "p")
        self.assertFalse(any(c[0] == "POST" for c in fake.calls))


class TestElearning(unittest.TestCase):
    def test_ics(self):
        items = elearning.parse_ics(fx("moodle_calendar.ics"), WITA)
        self.assertEqual(len(items), 4)
        rag = items[0]
        self.assertEqual(rag.title, "Evaluasi RAG is due")
        self.assertEqual(rag.course, "Kecerdasan Bisnis, Paralel 2")
        # 16 Dec 16:00 UTC is Thursday 17 Dec 00:00 in Banjarmasin, like the e-learning page shows
        self.assertEqual(rag.due.astimezone(WITA).strftime("%a %d %b %H:%M"), "Thu 17 Dec 00:00")
        self.assertEqual(items[1].due.astimezone(WITA).strftime("%d %H:%M"), "17 08:00")
        self.assertEqual(items[3].due.astimezone(WITA).strftime("%d %H:%M"), "28 23:59")  # all-day event

    def test_window(self):
        now = datetime(2026, 12, 15, 11, 30, tzinfo=WITA)
        kept = elearning.within(elearning.parse_ics(fx("moodle_calendar.ics"), WITA), now, 7)
        self.assertEqual([d.title for d in kept], ["Evaluasi RAG is due", "UAS VISDAT is due"])

    def test_sesskey(self):
        self.assertEqual(elearning.extract_sesskey(fx("moodle_dashboard.html")), "AbC123xyz")


class TestPresensi(unittest.TestCase):
    def test_states(self):
        items = presensi.parse_meetings(json.loads(fx("presensi_grid.json")), "Manajemen Proyek TI", WITA)
        now = datetime(2026, 12, 15, 11, 30, tzinfo=WITA)
        states = {i.meeting: i.state(now) for i in items}
        self.assertEqual(states, {"Pertemuan 1": "done", "Pertemuan 13": "done", "Pertemuan 14": "missed",
                                  "Pertemuan 15": "open", "Pertemuan 16": "upcoming", "Pertemuan 12": "done"})

    def test_window_without_flag_still_open(self):
        items = presensi.parse_meetings(json.loads(fx("presensi_grid.json")), "X", WITA)
        p16 = [i for i in items if i.meeting == "Pertemuan 16"][0]
        self.assertEqual(p16.state(datetime(2026, 12, 21, 10, 30, tzinfo=WITA)), "open")

    def test_classes(self):
        cls = presensi.parse_classes(json.loads(fx("krs_grid.json")))
        self.assertEqual(cls, [{"id_kelas": "552010001403", "course": "Manajemen Proyek TI",
                                "code": "STI5136", "schedule": "Senin, 09:40-12:10 A.16"}])

    def test_nice_name(self):
        self.assertEqual(presensi.nice_name("LAYANAN DAN SISTEM VIRTUAL"), "Layanan dan Sistem Virtual")
        self.assertEqual(presensi.nice_name("MANAJEMEN PROYEK TI"), "Manajemen Proyek TI")

    def test_bad_payload(self):
        with self.assertRaises(RuntimeError):
            presensi.parse_meetings({"code": 401, "message": "Unauthorized", "data": []}, "X", WITA)


class TestCourses(unittest.TestCase):
    base = "https://elearning.ulm.ac.id"

    def test_course_page(self):
        c = courses.Course(id="549", name="Visualisasi Data", url="")
        acts, sec = courses.parse_course_page(fx("course_page.html"), c, self.base)
        self.assertEqual(sec, [])  # all sections are on the page already
        got = {(a.cmid, a.modtype, a.name, a.section, a.completion) for a in acts}
        self.assertEqual(got, {
            ("13003", "forum", "Forum Diskusi", "General", ""),
            ("12266", "assign", "Tugas 1", "Pertemuan 1", "done"),
            ("12270", "resource", "Materi 1", "Pertemuan 1", "not done"),
            ("13001", "assign", "UAS VISDAT", "UAS", ""),
            ("13002", "quiz", "Kuis 2", "UAS", ""),
        })

    def test_one_section_per_page(self):
        c = courses.Course(id="600", name="X", url="")
        acts, sec = courses.parse_course_page(fx("course_page_onesection.html"), c, self.base)
        self.assertEqual(sec, [f"{self.base}/course/view.php?id=600&section=1",
                               f"{self.base}/course/view.php?id=600&section=2"])  # not course 999
        self.assertEqual([a.name for a in acts], ["Pengumuman"])

    def test_activity_pages(self):
        a = courses.Activity("12266", "549", "VD", "", "assign", "Tugas 1", "")
        courses.parse_activity_page(fx("assign_submitted.html"), a, WITA)
        self.assertEqual(a.opens, "2026-08-27T08:00:00+08:00")
        self.assertEqual(a.due, "2026-08-27T12:00:00+08:00")
        self.assertEqual(a.submission, "Submitted for grading")
        self.assertEqual(a.grading, "Not graded")
        q = courses.Activity("13002", "549", "VD", "", "quiz", "Kuis 2", "")
        courses.parse_activity_page(fx("quiz_id.html"), q, WITA)  # Indonesian labels and months
        self.assertEqual((q.opens, q.closes), ("2026-12-14T13:00:00+08:00", "2026-12-19T23:59:00+08:00"))
        f = courses.Activity("13003", "549", "VD", "", "forum", "F", "")
        courses.parse_activity_page(fx("forum_plain.html"), f, WITA)
        self.assertEqual((f.opens, f.due, f.closes), ("", "", ""))

    def test_dates(self):
        p = courses.parse_moodle_date
        self.assertEqual(p("Thursday, 17 December 2026, 12:00 AM", WITA).hour, 0)
        self.assertEqual(p("Thursday, 17 December 2026, 12:30 PM", WITA).hour, 12)
        self.assertEqual(p("Kamis, 17 Desember 2026, 08.00", WITA).hour, 8)
        self.assertIsNone(p("no date here", WITA))

    def test_course_lists(self):
        self.assertEqual([c.id for c in courses.parse_course_list_ajax(json.loads(fx("course_list.json")))], ["549"])
        self.assertEqual([c.id for c in courses.parse_course_list_select(fx("calendar_select.html"))], ["555", "549"])

    def test_full_scan_reads_every_course_and_page(self):
        base = self.base
        idp = f"{base}/auth/saml2/login.php?wants&idp=abc&passive=off"
        public = json.dumps([{"error": False, "data": {"identityproviders": [{"name": "SAML", "url": idp}]}}])
        two = json.dumps([{"error": False, "data": {"courses": [
            {"id": 549, "fullname": "Visualisasi Data"}, {"id": 600, "fullname": "Game"}]}}])
        pages = {"12266": "assign_submitted.html", "13001": "assign_open.html", "13002": "quiz_id.html",
                 "13003": "forum_plain.html", "20001": "forum_plain.html", "20010": "assign_open.html"}

        def mod(url, kw):
            cmid = url.split("id=")[1]
            return FakeResp(url, fx(pages[cmid]))

        def course(url, kw):
            if "id=549" in url:
                return FakeResp(url, fx("course_page.html"))
            if "section=2" in url:
                return FakeResp(url, fx("course_page_section2.html"))
            if "section=1" in url:
                return FakeResp(url, "<html></html>")
            return FakeResp(url, fx("course_page_onesection.html"))

        fake = FakeSession({
            ("GET", f"{base}/lib/ajax/service-nologin.php"): public,
            ("GET", idp): "<html>in</html>",
            ("GET", f"{base}/my/"): fx("moodle_dashboard.html"),
            ("POST", f"{base}/lib/ajax/service.php"): two,
            ("GET", f"{base}/course/view.php"): course,
            ("GET", f"{base}/mod/"): mod,
        })
        lines = []
        found = courses.scan_all(SafeSession(session=fake), base, "u", "p", WITA, lines.append, delay=0)
        self.assertEqual([len(c.activities) for c in found], [5, 2])
        self.assertEqual(found[1].sections_read, 3)
        uas = [a for a in found[0].activities if a.cmid == "13001"][0]
        self.assertEqual(uas.due, "2026-12-17T08:00:00+08:00")
        self.assertEqual(uas.submission, "No submissions have been made yet")
        # the resource has no dates, so its page isn't opened
        self.assertFalse(any("/mod/resource/" in c[1] for c in fake.calls))
        self.assertTrue(any("Tugas Minggu 2" in l for l in lines))
        posts = [c for c in fake.calls if c[0] == "POST"]
        self.assertEqual(len(posts), 1)  # only the read-only course list

    def test_one_bad_course_doesnt_stop_the_rest(self):
        base = self.base
        fake = FakeSession({
            ("GET", f"{base}/lib/ajax/service-nologin.php"): "[]",
            ("GET", f"{base}/auth/saml2/login.php"): "<html>in</html>",
            ("GET", f"{base}/my/"): fx("moodle_dashboard.html"),
            ("POST", f"{base}/lib/ajax/service.php"): json.dumps([{"error": False, "data": {"courses": [
                {"id": 1000, "fullname": "Broken"}, {"id": 549, "fullname": "Visualisasi Data"}]}}]),
            ("GET", f"{base}/course/view.php?id=1000"): lambda u, k: FakeResp(u, "", 500),
            ("GET", f"{base}/course/view.php?id=549"): fx("course_page.html"),
            ("GET", f"{base}/mod/"): fx("forum_plain.html"),
        })
        found = courses.scan_all(SafeSession(session=fake), base, "u", "p", WITA, lambda m: None, delay=0)
        self.assertTrue(found[0].failed)
        self.assertEqual(len(found[1].activities), 5)


class TestChanges(unittest.TestCase):
    def test_diff(self):
        old = {"a": {"name": "T1", "due": "1"}, "b": {"name": "T2", "due": "2"}}
        new = {"a": {"name": "T1", "due": "9"}, "c": {"name": "T3", "due": "3"}}
        ch = diff("elearning", old, new, ["name", "due"], lambda r: r["name"])
        self.assertEqual(sorted((c.kind, c.key, c.field) for c in ch),
                         [("changed", "a", "due"), ("new", "c", ""), ("removed", "b", "")])

    def test_two_runs_report_only_changes(self):
        cfg = Config(lookahead_days=14)
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "state", Path(tmp) / "logs")
            t1 = datetime(2026, 12, 15, 9, 0, tzinfo=WITA)
            t2 = datetime(2026, 12, 15, 11, 30, tzinfo=WITA)
            log1 = store.new_run_log(t1)
            first = cli.compare_and_save(cli.demo_results(cfg, t1, False), store, t1, log1)
            log1.close()
            text1 = cli.render(first, [], cfg, t1)
            self.assertIn("first check", text1)
            self.assertIn("UAS VISDAT", text1)  # first run lists what's coming up
            self.assertNotIn("Tugas 1", text1)  # submitted, so not listed

            # same data again an hour later: nothing changed
            same = cli.compare_and_save(cli.demo_results(cfg, t1, False), store, t1, lambda m: None)
            self.assertEqual(same["elearning-courses"][0], [])
            self.assertEqual(same["presensi"][0], [])

            log2 = store.new_run_log(t2)
            second = cli.compare_and_save(cli.demo_results(cfg, t2, True), store, t2, log2)
            log2.close()
            text2 = cli.render(second, [], cfg, t2, log_path=log2.path)
            self.assertIn("NEW      Visualisasi Data: Poster A3 (assign, due Rab 16 Dec 23:59)", text2)
            self.assertIn("CHANGED  Visualisasi Data: UAS VISDAT: due date Kam 17 Dec 2026 08:00 -> Jum 18 Dec 2026 08:00", text2)
            self.assertIn("CHANGED  Manajemen Proyek TI, Pertemuan 15: presensi upcoming -> open (until Sel 15 Dec 13:00)", text2)
            self.assertNotIn("Tugas 1", text2)  # unchanged things aren't printed
            self.assertNotIn("Kuis 2", text2)

            # the log holds every activity read and the changes; changes.jsonl keeps history
            history = (Path(tmp) / "logs" / "changes.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(history), 3)
            self.assertIn("Poster A3", log2.path.read_text(encoding="utf-8"))
            saved = json.loads((Path(tmp) / "state" / "elearning-courses.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["items"]["cm:13001"]["due"], "2026-12-18T08:00:00+08:00")

            notes = cli.notifications(second, cfg, t2, {})
            titles = sorted(t for t, _ in notes)
            self.assertIn("Presensi is open", titles)
            self.assertIn("New deadline", titles)
            self.assertIn("Deadline moved", titles)

    def test_failed_pages_dont_look_like_changes(self):
        old = {"cm:1": {"course_id": "9", "modtype": "assign", "due": "2026-12-20T08:00:00+08:00", "page_read": True},
               "cm:2": {"course_id": "8", "modtype": "assign", "due": "x", "page_read": True}}
        new = {"cm:2": {"course_id": "8", "modtype": "assign", "due": "", "page_read": False}}
        cli.carry_over(old, new, {"9"})
        self.assertEqual(new["cm:1"]["due"], "2026-12-20T08:00:00+08:00")  # course 9 couldn't be read
        self.assertEqual(new["cm:2"]["due"], "x")  # its page couldn't be read

    def test_log_rotation(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "s", Path(tmp) / "l", keep_logs=3)
            for h in range(6):
                store.new_run_log(datetime(2026, 12, 15, h, 0, tzinfo=WITA)).close()
            self.assertEqual(len(list((Path(tmp) / "l").glob("run-*.log"))), 3)

    def test_main_demo_exit_code(self):
        self.assertEqual(cli.main(["--demo", "--env", str(FIX / "missing.env")]), 0)


class TestSignInWindow(unittest.TestCase):
    """SIMARI's real login page (seen Dec 2026) uses an invisible reCAPTCHA v3."""
    base = "https://elearning.ulm.ac.id"

    def test_real_simari_page_is_seen_as_captcha(self):
        html = fx("simari_login_recaptcha_v3.html")
        form = find_login_form(html)
        self.assertIsNotNone(form)
        _, captcha = parse_forms(html)
        self.assertTrue(captcha)
        fake = FakeSession({("GET", self.base): lambda u, k: FakeResp(
            "https://simari.ulm.ac.id/login/module.php/core/loginuserpass.php?AuthState=x", html)})
        with self.assertRaises(CaptchaRequired) as cm:
            sso_login(SafeSession(session=fake), f"{self.base}/auth/saml2/login.php", "u", "p")
        self.assertIn("--login", str(cm.exception))
        self.assertFalse([c for c in fake.calls if c[0] == "POST"])  # the password is never sent

    def test_saved_signin_is_used_without_a_password(self):
        # No username/password in .env, but a saved sign-in exists: the course scan is tried.
        fake = FakeSession({
            ("GET", f"{self.base}/lib/ajax/service-nologin.php"): "[]",
            ("GET", f"{self.base}/auth/saml2/login.php"): "<html>in</html>",
            ("GET", f"{self.base}/my/"): fx("moodle_dashboard.html"),
            ("POST", f"{self.base}/lib/ajax/service.php"): fx("course_list.json"),
            ("GET", f"{self.base}/course/view.php"): fx("course_page.html"),
            ("GET", f"{self.base}/mod/"): fx("forum_plain.html"),
            ("GET", "https://portalakademik-mhs.ulm.ac.id/saml/initLogin"): "<html>portal</html>",
            ("GET", "https://portalakademik-mhs.ulm.ac.id/Presensi/krsGrid"): fx("krs_grid.json"),
            ("GET", "https://portalakademik-mhs.ulm.ac.id/Presensi/presensiGrid/"): fx("presensi_grid.json"),
        })
        cfg = Config(delay=0)
        now = datetime(2026, 12, 15, 9, 0, tzinfo=WITA)
        results, errors = cli.collect(cfg, SafeSession(session=fake), lambda m: None, now, saved_signin=True)
        self.assertEqual(errors, [])
        self.assertEqual(len(results["elearning-courses"][0]), 5)
        self.assertEqual(len(results["presensi"][0]), 6)
        # without it, the user is told to sign in
        _, errors = cli.collect(cfg, SafeSession(session=fake), lambda m: None, now)
        self.assertTrue(all("--login" in e for e in errors))

    def test_expired_signin_asks_for_login_again(self):
        fake = FakeSession({
            ("GET", f"{self.base}/lib/ajax/service-nologin.php"): "[]",
            ("GET", f"{self.base}/auth/saml2/login.php"): fx("simari_login_recaptcha_v3.html"),
            ("GET", "https://portalakademik-mhs.ulm.ac.id/saml/initLogin"): fx("simari_login_recaptcha_v3.html"),
        })
        _, errors = cli.collect(Config(delay=0), SafeSession(session=fake), lambda m: None,
                                datetime(2026, 12, 15, 9, 0, tzinfo=WITA), saved_signin=True)
        self.assertEqual(len(errors), 2)
        self.assertTrue(all("python check.py --login" in e for e in errors))

    def test_signed_in_at(self):
        f = browser_login.signed_in_at
        self.assertTrue(f("https://elearning.ulm.ac.id/my/", "elearning.ulm.ac.id"))
        self.assertTrue(f("https://elearning.ulm.ac.id/", "elearning.ulm.ac.id"))
        self.assertFalse(f("https://elearning.ulm.ac.id/auth/saml2/login.php?wants", "elearning.ulm.ac.id"))
        self.assertFalse(f("https://elearning.ulm.ac.id/login/index.php", "elearning.ulm.ac.id"))
        self.assertFalse(f("https://simari.ulm.ac.id/login/module.php/core/loginuserpass.php", "elearning.ulm.ac.id"))
        self.assertTrue(f("https://portalakademik-mhs.ulm.ac.id/Dashboard", "portalakademik-mhs.ulm.ac.id"))
        self.assertFalse(f("https://portalakademik-mhs.ulm.ac.id/saml/acs", "portalakademik-mhs.ulm.ac.id"))

    def test_window_flow_with_a_fake_browser(self):
        """Walks the --login flow with a stand-in for Playwright: the window opens on
        SIMARI, the person signs in, the tool waits, visits the portal and saves cookies."""
        import types
        from unittest import mock

        class Page:
            def __init__(self, ctx, urls):
                self.context, self._urls = ctx, list(urls)

            @property
            def url(self):
                return self._urls.pop(0) if len(self._urls) > 1 else self._urls[0]

            def goto(self, url):
                self.context.visited.append(url)

            def evaluate(self, js):
                return "Mozilla/5.0 Test"

        class Ctx:
            def __init__(self):
                self.visited, self.closed = [], False
                self.pages = [Page(self, ["about:blank",
                                          "https://simari.ulm.ac.id/login/module.php/core/loginuserpass.php",
                                          "https://simari.ulm.ac.id/login/module.php/core/loginuserpass.php",
                                          "https://elearning.ulm.ac.id/my/"])]

            def new_page(self):
                p = Page(self, ["https://portalakademik-mhs.ulm.ac.id/saml/acs",
                                "https://portalakademik-mhs.ulm.ac.id/Dashboard"])
                self.pages.append(p)
                return p

            def cookies(self):
                return [{"name": "MoodleSession", "value": "m", "domain": "elearning.ulm.ac.id", "path": "/"},
                        {"name": "SimpleSAMLAuthToken", "value": "s", "domain": ".simari.ulm.ac.id", "path": "/"},
                        {"name": "_ga", "value": "g", "domain": ".google.com", "path": "/"}]

            def close(self):
                self.closed = True

        ctx = Ctx()

        class PW:
            def __init__(self):
                self.chromium = types.SimpleNamespace(launch_persistent_context=self.launch)
                self.launched = []

            def launch(self, profile, headless, viewport, **kw):
                self.launched.append((kw.get("channel"), headless))
                return ctx

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        pw = PW()
        sync_api = types.ModuleType("playwright.sync_api")
        sync_api.sync_playwright = lambda: pw
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(sys.modules, {"playwright": types.ModuleType("playwright"),
                                              "playwright.sync_api": sync_api}), \
                mock.patch.object(browser_login.time, "sleep", lambda s: None):
            path = Path(tmp) / "session.json"
            n = browser_login.browser_login(
                "https://elearning.ulm.ac.id/auth/saml2/login.php?wants", "elearning.ulm.ac.id",
                "https://portalakademik-mhs.ulm.ac.id/saml/initLogin", "portalakademik-mhs.ulm.ac.id",
                path, Path(tmp) / "profile", log=lambda m: None)
            self.assertEqual(n, 2)  # the google.com cookie is dropped
            self.assertEqual(pw.launched, [("chrome", False)])  # a visible window
            self.assertEqual(ctx.visited[1], "https://portalakademik-mhs.ulm.ac.id/saml/initLogin")
            self.assertTrue(ctx.closed)

            import requests
            sess = SafeSession(session=requests.Session())
            info = saved_session.load_into(sess, path)
            self.assertEqual(info["loaded"], 2)
            self.assertEqual(sess.s.headers["User-Agent"], "Mozilla/5.0 Test")
            self.assertEqual(sess.s.cookies.get("MoodleSession", domain="elearning.ulm.ac.id"), "m")
            saved_session.save_back(sess, path, info)
            self.assertEqual(len(json.loads(path.read_text())["cookies"]), 2)

    def test_expired_cookies_are_skipped(self):
        import requests
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "session.json"
            saved_session.save_browser_cookies(path, [
                {"name": "old", "value": "1", "domain": "elearning.ulm.ac.id", "path": "/", "expires": 1000},
                {"name": "new", "value": "2", "domain": "elearning.ulm.ac.id", "path": "/", "expires": -1}], "UA")
            sess = SafeSession(session=requests.Session())
            self.assertEqual(saved_session.load_into(sess, path)["loaded"], 1)

    def test_no_playwright_gives_install_hint(self):
        from unittest import mock
        with mock.patch.dict(sys.modules, {"playwright": None, "playwright.sync_api": None}):
            with self.assertRaises(RuntimeError) as cm:
                browser_login.browser_login("u", "h", None, "p", Path("x"), Path("y"))
        self.assertIn("pip install playwright", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
