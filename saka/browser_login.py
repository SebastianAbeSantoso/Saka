from __future__ import annotations

import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

from .saved_session import save_browser_cookies

INSTALL_HINT = ("Jendela masuk memerlukan Playwright. Jalankan:\n"
                "  python -m pip install playwright\n"
                "Jika Chrome dan Edge tidak tersedia, jalankan juga:  python -m playwright install chromium")

LOGIN_PATH_PARTS = ("/login", "/auth/", "/saml/", "/simplesaml", "/module.php")


def signed_in_at(url: str, host: str) -> bool:
    p = urlparse(url or "")
    if p.scheme != "https" or p.netloc.lower() != host.lower():
        return False
    path = p.path.lower()
    return not any(part in path for part in LOGIN_PATH_PARTS)


def _wait_for(page, host: str, timeout: float, what: str, log) -> None:
    end = time.time() + timeout
    while time.time() < end:
        for pg in page.context.pages:
            try:
                if signed_in_at(pg.url, host):
                    return
            except Exception:
                pass
        time.sleep(1)
    raise TimeoutError(f"Waktu masuk ke {what} habis setelah {int(timeout // 60)} menit.")


def _launch(pw, profile_dir: Path, log, *, headless=False):
    tried = []
    for channel in ("chrome", "msedge", None):
        try:
            kw = {"channel": channel} if channel else {}
            ctx = pw.chromium.launch_persistent_context(str(profile_dir), headless=headless,
                                                       viewport=None, **kw)
            log(f"Membuka {'Chromium bawaan' if channel is None else channel}")
            return ctx
        except Exception as e:
            tried.append(f"{channel or 'chromium'}: {str(e).splitlines()[0][:120]}")
    raise RuntimeError("Gagal membuka jendela peramban.\n  " + "\n  ".join(tried) + "\n" + INSTALL_HINT)


def browser_login(start_url: str, elearning_host: str, portal_url: str | None, portal_host: str,
                  session_path: Path, profile_dir: Path, timeout: float = 300, log=print) -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise RuntimeError(INSTALL_HINT) from None

    with sync_playwright() as pw:
        ctx = _launch(pw, profile_dir, log)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(start_url)
            log("Masuk ke SIMARI di jendela peramban yang baru terbuka.")
            log("Jendela ini akan tertutup otomatis setelah kamu masuk (batas waktu "
                f"{int(timeout // 60)} menit).")
            _wait_for(page, elearning_host, timeout, "e-learning", log)
            log("Berhasil masuk ke Moodle")
            if portal_url:
                page = ctx.new_page()
                page.goto(portal_url)
                _wait_for(page, portal_host, 90, "Portal Akademik", log)
                log("Berhasil masuk ke Portal Akademik")
            ua = page.evaluate("navigator.userAgent")
            n = save_browser_cookies(session_path, ctx.cookies(), ua)
        finally:
            ctx.close()
    log(f"Sesi tersimpan ({n} kuki) di {session_path}")
    return n


APP_HOSTS = {"elearning.ulm.ac.id", "portalakademik-mhs.ulm.ac.id"}
SIMARI = "https://simari.ulm.ac.id"


def _sign_in_page(page, start_url, username, password):
    host = urlparse(start_url).netloc
    if host not in APP_HOSTS or urlparse(start_url).scheme != "https":
        raise ValueError("Unexpected SAML start URL")
    page.set_default_timeout(12000)
    page.goto(start_url, wait_until="domcontentloaded", timeout=25000)
    page.wait_for_url(lambda url: signed_in_at(url, host) or
                      url.startswith(SIMARI + "/login/"), wait_until="domcontentloaded")
    if signed_in_at(page.url, host):
        return
    form = page.locator("form#form-login")
    button = form.locator('button[type="submit"]')
    button.wait_for(state="visible")
    if not button.evaluate("""(b, origin) => {
        const f = b.form;
        return location.origin === origin && f && f.id === 'form-login' &&
            f.method === 'post' && new URL(f.action).origin === origin &&
            new URL(f.action).pathname.startsWith('/login/') &&
            !b.hasAttribute('formaction') && !b.hasAttribute('formmethod') &&
            !f.querySelector('input[name="username"][form],input[name="password"][form]');
    }""", SIMARI):
        raise ValueError("Unexpected login form")
    form.locator('input[name="username"]').fill(username)
    form.locator('input[type="password"][name="password"]').fill(password)
    button.click()
    page.wait_for_url(lambda url: signed_in_at(url, host),
                      wait_until="domcontentloaded", timeout=25000)


def automatic_login(start_url, username, password, session_path, log):
    from playwright.sync_api import sync_playwright
    from .saved_session import _ours

    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        ctx = _launch(pw, Path(tmp), log, headless=True)
        try:
            page = ctx.new_page()
            _sign_in_page(page, start_url, username, password)
            cookies = [c for c in ctx.cookies() if _ours(c["domain"])]
            if not cookies:
                raise RuntimeError("No ULM cookies")
            save_browser_cookies(session_path, cookies, page.evaluate("navigator.userAgent"))
        finally:
            ctx.close()
