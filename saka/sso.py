from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

try:
    import requests
except ImportError:
    requests = None

USER_AGENT = "saka/1.0 (pemantau tenggat dan presensi)"

BLOCKED_PATH_PARTS = (
    "buat_presensi",
    "absen",
    "/mod/quiz/startattempt",
    "/mod/quiz/attempt",
    "/mod/quiz/processattempt",
    "togglecompletion",
    "logout",
)
BLOCKED_QUERY_PARTS = ("action=", "sesskey=")


class CaptchaRequired(RuntimeError):
    pass


class LoginFailed(RuntimeError):
    pass


class UnsafeRequest(RuntimeError):
    pass


@dataclass
class Form:
    action: str = ""
    method: str = "get"
    fields: list[tuple[str, str, str]] = field(default_factory=list)
    raw_attrs: dict[str, str] = field(default_factory=dict)

    def has_password(self) -> bool:
        return any(t == "password" for _, t, _ in self.fields)

    def names(self) -> list[str]:
        return [n for n, _, _ in self.fields]


class _FormParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.forms: list[Form] = []
        self._cur: Form | None = None
        self._textarea: tuple[str, list[str]] | None = None
        self.captcha_markers: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        cls = a.get("class", "").lower()
        for marker in ("g-recaptcha", "h-captcha", "cf-turnstile", "frc-captcha"):
            if marker in cls:
                self.captcha_markers.append(marker)
        if tag == "script":
            src = a.get("src", "").lower()
            for marker in ("recaptcha", "hcaptcha", "turnstile"):
                if marker in src:
                    self.captcha_markers.append(marker)
        if tag == "img" and re.search(r"captcha", a.get("src", "") + a.get("id", ""), re.I):
            self.captcha_markers.append("image-captcha")

        if tag == "form":
            self._cur = Form(action=a.get("action", ""), method=(a.get("method") or "get").lower(), raw_attrs=a)
            self.forms.append(self._cur)
        elif self._cur is not None and tag == "input":
            name = a.get("name")
            itype = (a.get("type") or "text").lower()
            if re.search(r"captcha|verifycode", (name or "") + a.get("id", ""), re.I):
                self.captcha_markers.append("captcha-field")
            if name and itype not in ("submit", "button", "image", "reset", "file"):
                if itype in ("checkbox", "radio") and "checked" not in a:
                    return
                self._cur.fields.append((name, itype, a.get("value", "")))
        elif self._cur is not None and tag == "textarea":
            self._textarea = (a.get("name", ""), [])

    def handle_data(self, data):
        if self._textarea is not None:
            self._textarea[1].append(data)

    def handle_endtag(self, tag):
        if tag == "textarea" and self._textarea is not None and self._cur is not None:
            name, parts = self._textarea
            if name:
                self._cur.fields.append((name, "textarea", "".join(parts)))
            self._textarea = None
        elif tag == "form":
            self._cur = None


def parse_forms(html: str) -> tuple[list[Form], list[str]]:
    p = _FormParser()
    p.feed(html)
    return p.forms, sorted(set(p.captcha_markers))


def find_login_form(html: str) -> Form | None:
    forms, _ = parse_forms(html)
    for f in forms:
        if f.has_password():
            return f
    return None


def find_saml_form(html: str) -> Form | None:
    forms, _ = parse_forms(html)
    for f in forms:
        names = {n for n in f.names()}
        if names & {"SAMLResponse", "SAMLRequest"}:
            return f
    return None


def fill_login_form(form: Form, username: str, password: str) -> dict[str, str]:
    data: dict[str, str] = {}
    user_done = False
    for name, itype, value in form.fields:
        if itype == "password":
            data[name] = password
        elif not user_done and itype in ("text", "email", "tel", "number") and not re.search(
            r"captcha|verify|search", name, re.I
        ):
            data[name] = username
            user_done = True
        else:
            data[name] = value
    if not user_done:
        raise LoginFailed("Kolom nama pengguna tidak ditemukan di halaman masuk SIMARI.")
    return data


class SafeSession:

    def __init__(self, timeout: float = 30.0, session=None):
        if session is None:
            if requests is None:
                raise RuntimeError("Paket 'requests' belum terpasang. Jalankan: pip install -r requirements.txt")
            session = requests.Session()
        self.s = session
        self.s.headers.update({"User-Agent": USER_AGENT})
        self.timeout = timeout
        self.browser_signin = None

    @staticmethod
    def _check_url(url: str, allow_query: bool = False) -> None:
        parsed = urlparse(url)
        path, query = parsed.path.lower(), parsed.query.lower()
        for part in BLOCKED_PATH_PARTS:
            if part in path:
                raise UnsafeRequest(f"Refusing to call {path}: it could change something.")
        if not allow_query and "/mod/" in path:
            for part in BLOCKED_QUERY_PARTS:
                if part in query:
                    raise UnsafeRequest(f"Refusing to open {path} with '{part}': it could change something.")

    def get(self, url: str, **kw):
        self._check_url(url)
        kw.setdefault("timeout", self.timeout)
        return self.s.get(url, **kw)

    def post_login(self, url: str, data: dict[str, str], **kw):
        self._check_url(url)
        kw.setdefault("timeout", self.timeout)
        return self.s.post(url, data=data, **kw)

    def post_saml(self, url: str, data: dict[str, str], **kw):
        if not ({"SAMLResponse", "SAMLRequest"} & set(data)):
            raise UnsafeRequest("Refusing a POST that isn't a SAML hand-off.")
        self._check_url(url)
        kw.setdefault("timeout", self.timeout)
        return self.s.post(url, data=data, **kw)

    def post_ajax_readonly(self, url: str, json_body, **kw):
        allowed = {"core_calendar_get_action_events_by_timesort", "core_webservice_get_site_info",
                   "core_course_get_enrolled_courses_by_timeline_classification"}
        methods = {c.get("methodname") for c in json_body}
        if not methods <= allowed or "/lib/ajax/service" not in url:
            raise UnsafeRequest(f"Refusing Moodle call(s): {sorted(methods - allowed)}")
        kw.setdefault("timeout", self.timeout)
        return self.s.post(url, json=json_body, **kw)


def follow_saml(sess: SafeSession, resp, max_hops: int = 6):
    for _ in range(max_hops):
        form = find_saml_form(resp.text)
        if form is None:
            return resp
        data = {n: v for n, _, v in form.fields}
        action = urljoin(resp.url, form.action) if form.action else resp.url
        resp = sess.post_saml(action, data)
    return resp


def _already_tried(start_url):
    raise LoginFailed("Gagal masuk secara otomatis. Jalankan `python check.py --login`.")


def sso_login(sess: SafeSession, start_url: str, username: str, password: str, save_login_page: str | None = None):
    resp = sess.get(start_url)
    resp = follow_saml(sess, resp)
    form = find_login_form(resp.text)
    if form is None:
        return resp

    if save_login_page:
        with open(save_login_page, "w", encoding="utf-8") as fh:
            fh.write(resp.text)

    if sess.browser_signin is not None:
        renew = sess.browser_signin
        sess.browser_signin = _already_tried
        renew(start_url)
        resp = follow_saml(sess, sess.get(start_url))
        if find_login_form(resp.text) is not None:
            _already_tried(start_url)
        return resp

    _, captcha = parse_forms(resp.text)
    if captcha:
        raise CaptchaRequired(
            "SIMARI meminta verifikasi CAPTCHA (" + ", ".join(captcha) + "). Untuk melanjutkan, "
            "jalankan `python check.py --login` dan masuk di jendela yang muncul. "
            "Saka akan menggunakan sesi ini hingga kedaluwarsa."
        )
    if not username or not password:
        raise LoginFailed("Masuk ke SIMARI terlebih dahulu. Jalankan `python check.py --login` (atau atur SIMARI_USERNAME "
                          "dan SIMARI_PASSWORD di .env).")

    data = fill_login_form(form, username, password)
    action = urljoin(resp.url, form.action) if form.action else resp.url
    if form.method == "post":
        resp = sess.post_login(action, data)
    else:
        raise LoginFailed("Formulir SIMARI tidak menggunakan POST. Saka tidak akan mengirim kata sandi melalui URL.")
    resp = follow_saml(sess, resp)

    if find_login_form(resp.text) is None and urlparse(resp.url).netloc != urlparse(start_url).netloc:
        resp = follow_saml(sess, sess.get(start_url))

    if find_login_form(resp.text) is not None:
        hint = _error_hint(resp.text)
        raise LoginFailed("SIMARI menolak permintaan masuk" + (f": {hint}" if hint else ".") +
                          " Periksa SIMARI_USERNAME (biasanya NIM) dan SIMARI_PASSWORD.")
    return resp


def _error_hint(html: str) -> str:
    m = re.search(r'class="[^"]*(?:alert|error|help-block|invalid-feedback)[^"]*"[^>]*>\s*([^<]{3,160})', html, re.I)
    return m.group(1).strip() if m else ""
