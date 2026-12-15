
from __future__ import annotations

import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

from .saved_session import save_browser_cookies

INSTALL_HINT = (
    "Jendela masuk memerlukan Playwright dan Firefox. Jalankan:\n"
    "  python -m pip install playwright playwright-stealth\n"
    "  python -m playwright install firefox"
)

LOGIN_PATH_PARTS = ("/login", "/auth/", "/saml/", "/simplesaml", "/module.php")

APP_HOSTS = {"elearning.ulm.ac.id", "portalakademik-mhs.ulm.ac.id"}
SIMARI = "https://simari.ulm.ac.id"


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
    raise TimeoutError(
        f"Waktu masuk ke {what} habis setelah {int(timeout // 60)} menit."
    )


def _launch(pw, profile_dir: Path, log, *, headless=False):
    import traceback

    try:
        log("Memulai Firefox...")
        from playwright_stealth import stealth_sync
        log("Playwright Stealth berhasil diimpor.")

        ctx = pw.firefox.launch_persistent_context(
            str(profile_dir),
            headless=headless,
            viewport=None,
        )

        log("Firefox berhasil dibuka.")

        def on_page(page):
            log("Menerapkan stealth...")
            stealth_sync(page)

        ctx.on("page", on_page)

        for page in ctx.pages:
            stealth_sync(page)

        if not ctx.pages:
            ctx.new_page()

        log("Firefox siap.")
        return ctx

    except Exception:
        error = traceback.format_exc()
        log(error)
        raise

def _sign_in_page(page, start_url, username, password):
    host = urlparse(start_url).netloc.lower()
    if host not in APP_HOSTS or urlparse(start_url).scheme != "https":
        raise ValueError("Unexpected SAML start URL")

    page.set_default_timeout(12000)
    page.goto(start_url, wait_until="domcontentloaded", timeout=30000)

    if signed_in_at(page.url, host):
        return

    username_input = page.locator('input[name="username"]')
    password_input = page.locator('input[type="password"][name="password"]')
    submit_button = page.locator('button[type="submit"]')

    username_input.wait_for(state="visible", timeout=10000)
    username_input.fill(username)
    password_input.fill(password)
    submit_button.click()

    page.wait_for_url(
        lambda url: signed_in_at(url, host),
        wait_until="domcontentloaded",
        timeout=30000,
    )

def _prefill(page, username, password, log):
    if not (username and password):
        return
    u = urlparse(page.url)
    if u.scheme != "https" or u.netloc.lower() != urlparse(SIMARI).netloc:
        return
    user = page.locator('input[name="username"]')
    try:
        user.wait_for(state="visible", timeout=15000)
    except Exception:
        return
    user.fill(username)
    page.locator('input[type="password"][name="password"]').fill(password)
    page.locator('button[type="submit"]').click()
    log("Username dan password sudah terisi. Mengirim formulir login.")

def browser_login(
    start_url: str,
    elearning_host: str,
    portal_url: str | None,
    portal_host: str,
    session_path: Path,
    profile_dir: Path,
    timeout: float = 300,
    log=print,
    username: str = "",
    password: str = "",
) -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise RuntimeError(INSTALL_HINT) from None

    n = 0

    with sync_playwright() as pw:
        ctx = _launch(pw, profile_dir, log)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(portal_url or start_url)
            _prefill(page, username, password, log)

            log("Masuk ke SIMARI di jendela peramban yang baru terbuka.")
            log(
                "Jendela ini akan tertutup otomatis setelah kamu masuk "
                f"(batas waktu {int(timeout // 60)} menit)."
            )

            if portal_url:
                _wait_for(page, portal_host, 90, "Portal Akademik", log)
                log("Berhasil masuk ke Portal Akademik")
                page.goto(start_url)

            _wait_for(page, elearning_host, timeout, "e-learning", log)
            log("Berhasil masuk ke Moodle")

            ua = page.evaluate("navigator.userAgent")
            n = save_browser_cookies(session_path, ctx.cookies(), ua)

            log(f"Sesi tersimpan ({n} kuki) di {session_path}")

        finally:
            ctx.close()

    return n


def automatic_login(
    start_url,
    username,
    password,
    session_path,
    log,
):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise RuntimeError(INSTALL_HINT) from None

    from .saved_session import _ours

    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        ctx = _launch(pw, Path(tmp), log, headless=True)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            _sign_in_page(page, start_url, username, password)

            cookies = [c for c in ctx.cookies() if _ours(c["domain"])]
            if not cookies:
                raise RuntimeError("No ULM cookies")

            save_browser_cookies(
                session_path,
                cookies,
                page.evaluate("navigator.userAgent"),
            )

        finally:
            ctx.close()