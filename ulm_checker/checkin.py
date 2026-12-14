"""One-shot browser check-in for a meeting the student has confirmed attending."""
from __future__ import annotations

import hashlib
import re
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from . import automation as auto
from .browser_login import _launch
from .presensi import parse_meetings
from .saved_session import _ours


def identity(key, record):
    return hashlib.sha256("|".join((key, record["opens"], record["closes"],
                                    record["course"], record["meeting"])).encode()).hexdigest()


def eligible(key, r, now):
    if not (r.get("self_service") and r.get("opens") and r.get("closes")
            and re.fullmatch(r"presensi:[0-9]+:[0-9]+", key)
            and r.get("status", "").strip().casefold() in ("", "tanpa keterangan")):
        return False
    start, end = (datetime.fromisoformat(r[k]) for k in ("opens", "closes"))
    return start - timedelta(minutes=15) <= now < end and start < end


def permit(folder, key, r, now):
    if not auto.preferences(folder)["auto_hadir"] or not eligible(key, r, now):
        raise ValueError("Refresh presensi and confirm only an active or imminent self-service meeting.")
    token = identity(key, r)
    if (folder / ("attempt-" + token)).exists():
        raise ValueError("Already attempted. Verify your status in Portal Akademik.")
    auto.write(folder / "confirmed.json", {"token": token, "until": (now + timedelta(minutes=30)).isoformat()})


def confirmed(folder, now):
    info = auto.read(folder / "confirmed.json", {})
    if info and now < datetime.fromisoformat(info["until"]):
        return info["token"]


def _click(page, key, r):
    """Only use an unambiguous, labelled control for the requested class and meeting."""
    _, class_id, meeting_id = key.split(":")
    page.set_default_timeout(6000)
    page.goto(auto.PORTAL, wait_until="domcontentloaded", timeout=20000)
    def on_portal():
        u = urlsplit(page.url)
        return (u.scheme == "https" and u.netloc == urlsplit(auto.PORTAL).netloc
                and (u.path == "/Presensi" or u.path.startswith("/Presensi/")))
    if not on_portal():
        raise ValueError("Not on attendance page")
    course = page.get_by_text(r["course"], exact=True)
    if not course.count():
        course = page.get_by_text(re.compile(r"^\s*" + re.escape(r["course"]) + r"\s*$", re.I))
    course.wait_for(state="visible")
    group = course.locator("xpath=ancestor::tr[1]")
    expand = group.get_by_role("button", name=re.compile(r"^(Detail|Lihat Presensi|Daftar Pertemuan)$", re.I))
    if expand.count() == 1:
        expand.click()
    # A matching number like "15" alone is ambiguous across courses.
    row = page.locator(f'tr[data-id-kelas="{class_id}"][data-kode-pertemuan="{meeting_id}"]')
    if not row.count():
        row = page.locator("tr").filter(has=page.get_by_text(r["meeting"], exact=True)).filter(
            has=page.get_by_text(re.compile(r"^\s*" + re.escape(r["course"]) + r"\s*$", re.I)))
        row = row.locator('xpath=self::tr[not(@data-id-kelas) and not(@data-kode-pertemuan)]')
    submit = row.get_by_role("button", name=re.compile(r"^(Hadir|Saya Hadir|Tandai Hadir)$", re.I))
    submit.wait_for(state="visible")
    if row.count() != 1 or not on_portal() or row.locator("input:visible,select:visible,textarea:visible").count():
        raise ValueError("Manual step needed")
    now = datetime.now(datetime.fromisoformat(r["opens"]).tzinfo)
    if not datetime.fromisoformat(r["opens"]) <= now < datetime.fromisoformat(r["closes"]):
        raise ValueError("Window changed")
    submit.click()
    page.wait_for_timeout(1200)


def inspect_controls(page):
    """Only predefined vocabulary and counts. Never save page text or attribute values."""
    if urlsplit(page.url).netloc != urlsplit(auto.PORTAL).netloc:
        return "Outside Portal Akademik. Check your login."
    return page.evaluate("""() => {
      const shown = e => e.getClientRects().length > 0;
      const controls = [...document.querySelectorAll(
        'button,a,[role="button"],input[type="submit"],input[type="button"]')].filter(shown);
      const labels = ['hadir','saya hadir','tandai hadir','isi presensi','presensi','absen',
        'presensi mandiri','buat presensi','lakukan presensi','detail','lihat presensi',
        'daftar pertemuan','masuk','login'];
      const names = controls.map(e=>(e.innerText || e.getAttribute('aria-label') ||
        e.getAttribute('title') || '').trim().toLowerCase());
      const known = labels.filter(s=>names.includes(s));
      const attrs = ['data-id-kelas','data-kode-pertemuan','data-id','data-key','data-index',
        'data-id_kelas','data-kode_pertemuan','aria-label','title','onclick'];
      const fields = ['kode_pertemuan','id_kelas','kode_presensi','kode','token','password'];
      return 'Rows: '+document.querySelectorAll('tr').length+
        ' · Visible controls: '+controls.length+
        ' · Known labels: '+(known.join(', ')||'none')+
        ' · Attributes: '+(attrs.filter(s=>document.querySelector('['+s+']')).join(', ')||'none')+
        ' · Known fields: '+(fields.filter(s=>document.getElementsByName(s).length).join(', ')||'none');
    }""")


def browser_submit(sess, key, record, log):
    from playwright.sync_api import sync_playwright
    cookies = [dict(name=c.name, value=c.value, domain=c.domain, path=c.path, secure=c.secure)
               for c in sess.s.cookies if _ours(c.domain) and not c.is_expired()]
    if not cookies:
        raise ValueError("No active portal session")
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        ctx = _launch(pw, Path(tmp), log, headless=True)
        try:
            ctx.add_cookies(cookies)
            page = ctx.new_page()
            try:
                _click(page, key, record)
            except Exception:
                log("Presensi diagnostics · " + inspect_controls(page))
                raise
        finally:
            ctx.close()


def attempt(results, sess, cfg, folder, errors, log):
    if "presensi" not in results or not auto.preferences(folder)["auto_hadir"]:
        return
    now = datetime.now(cfg.tz)
    token = confirmed(folder, now)
    if not token:
        return
    records, summary, keep = results["presensi"]
    for key, r in records.items():
        if (identity(key, r) != token or not eligible(key, r, now) or not r["can_fill"]
                or datetime.fromisoformat(r["opens"]) > now):
            continue
        # Claim once before any click, including when a response is lost.
        try:
            (folder / ("attempt-" + token)).touch(exist_ok=False)
        except FileExistsError:
            return
        (folder / "confirmed.json").unlink(missing_ok=True)
        try:
            def trace(line):
                log(line)
                if line.startswith("Presensi diagnostics"):
                    auto.write(folder / "controls.json", {"note": line, "at": now.isoformat()})
            (folder / "controls.json").unlink(missing_ok=True)
            browser_submit(sess, key, r, trace)
            for delay in (0, 2):
                time.sleep(delay)
                resp = sess.get(f"{cfg.portal_base}/Presensi/presensiGrid/{r['class_id']}",
                                headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"})
                resp.raise_for_status()
                fresh = parse_meetings(resp.json(), r["course"], cfg.tz, r["class_id"])
                match = next((m for m in fresh if m.key == key), None)
                if match and match.status.casefold() == "hadir":
                    records[key] = match.as_record(datetime.now(cfg.tz))
                    results["presensi"] = (records, summary + " · Hadir verified", keep)
                    log("Portal verified Hadir for " + key)
                    return
        except Exception as exc:
            log("Check-in could not be verified: " + type(exc).__name__)
        errors.append("Hadir unverified. Check Portal Akademik now. No automatic retry.")
        return
