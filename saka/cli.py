from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

from . import courses as moodle
from . import elearning, notify, presensi, saved_session
from .config import Config, load_config
from .models import PresensiItem
from .sso import CaptchaRequired, LoginFailed, SafeSession
from .tracker import BULAN, DAYS_ID, Change, Store, diff, fmt_val

HERE = Path(__file__).resolve().parent.parent
FIXTURES = HERE / "tests" / "fixtures"

EL_FIELDS = ["name", "section", "modtype", "opens", "due", "closes", "cutoff", "submission", "grading", "completion"]
CAL_FIELDS = ["title", "course", "due"]
PR_FIELDS = ["window", "status", "opens", "closes"]

FIELD_NAMES = {"window": "presensi", "can_fill": "dapat diisi", "due": "tenggat", "opens": "dibuka",
               "closes": "ditutup", "cutoff": "batas akhir", "submission": "pengumpulan", "grading": "penilaian",
               "completion": "penyelesaian", "name": "nama", "section": "bagian", "status": "status",
               "modtype": "jenis", "title": "judul", "course": "mata kuliah"}

LABELS = {"open": "dibuka", "upcoming": "akan dibuka", "missed": "terlewat", "done": "selesai",
          "recheck": "periksa ulang", "closed": "ditutup", "unknown": "belum diketahui", "assign": "tugas", "quiz": "kuis",
          "resource": "berkas", "page": "halaman", "book": "buku", "folder": "folder", "url": "tautan",
          "Submitted for grading": "Sudah dikumpulkan", "Not graded": "Belum dinilai",
          "No submissions have been made yet": "Belum dikumpulkan", "Graded": "Sudah dinilai"}


def display(value):
    return LABELS.get(value, fmt_val(value))


DONE_SUBMISSION = ("submitted", "terkirim", "sudah dikumpulkan", "dikirim untuk dinilai")


def fmt_when(dt: datetime, tz) -> str:
    d = dt.astimezone(tz)
    return f"{DAYS_ID[d.weekday()]} {d:%d} {BULAN[d.month - 1]} {d:%H:%M}"


def fmt_left(delta: timedelta) -> str:
    secs = int(delta.total_seconds())
    if secs < 0:
        return "lewat tenggat"
    days, rem = divmod(secs, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    if days:
        return f"{days} hari {hours} jam lagi"
    if hours:
        return f"{hours} jam {mins} menit lagi"
    return f"{mins} menit lagi"


def _dt(s: str | None):
    return datetime.fromisoformat(s) if s else None


def el_label(r: dict) -> str:
    return f"{r.get('course', '')}: {r.get('name') or r.get('title') or '?'}".strip(": ")


def pr_label(r: dict) -> str:
    return f"{r.get('course', '')}, {r.get('meeting', '')}"


def change_line(c: Change, tz) -> str:
    r = c.record or {}
    if c.kind == "new":
        bits = []
        if r.get("modtype"):
            bits.append(display(r["modtype"]))
        dl = r.get("due") or r.get("closes") or r.get("cutoff")
        if dl and c.area == "elearning":
            bits.append(f"tenggat {fmt_when(_dt(dl), tz)}")
        if c.area == "presensi":
            bits.append(display(r.get("window", "unknown")))
            if r.get("opens"):
                bits.append(f"{fmt_when(_dt(r['opens']), tz)} hingga "
                            f"{fmt_when(_dt(r['closes']), tz) if r.get('closes') else '?'}")
        if r.get("submission"):
            bits.append(display(r["submission"]))
        bits = [b for b in bits if b]
        return f"BARU     {c.label}" + (f" ({', '.join(bits)})" if bits else "")
    if c.kind == "removed":
        return f"DIHAPUS  {c.label}"
    extra = ""
    if c.field == "window" and c.new == "open" and r.get("closes"):
        extra = f" (hingga {fmt_when(_dt(r['closes']), tz)})"
    show = display if c.field in ("window", "modtype", "submission", "grading", "completion") else fmt_val
    return f"BERUBAH  {c.label}: {FIELD_NAMES.get(c.field, c.field)} {show(c.old)} -> {show(c.new)}{extra}"


def is_done(r: dict) -> bool:
    sub = (r.get("submission") or "").lower()
    if any(w in sub for w in DONE_SUBMISSION):
        return True
    return r.get("completion") == "done" and r.get("modtype") != "quiz"


def current_lines(area: str, records: dict, cfg: Config, now: datetime) -> list[str]:
    tz, out = cfg.tz, []
    if area == "presensi":
        items = [PresensiItem.from_record(r) for r in records.values()]
        for p in sorted((p for p in items if p.state(now) == "open"), key=lambda p: p.closes or now):
            until = f" hingga {fmt_when(p.closes, tz)} ({fmt_left(p.closes - now)})" if p.closes else ""
            out.append(f"DIBUKA     {p.course}, {p.meeting}{until}")
        ups = sorted((p for p in items if p.state(now) == "upcoming" and p.opens
                      and p.opens <= now + timedelta(days=cfg.lookahead_days)), key=lambda p: p.opens)
        for p in ups[:15]:
            out.append(f"Akan dibuka  {p.course}, {p.meeting}: {fmt_when(p.opens, tz)} hingga "
                       f"{fmt_when(p.closes, tz) if p.closes else '?'}")
        missed = (p for p in items if p.state(now) == "missed" and p.closes and p.closes >= now - timedelta(days=14))
        for p in sorted(missed, key=lambda p: p.closes, reverse=True):
            out.append(f"Terlewat?  {p.course}, {p.meeting} (ditutup {fmt_when(p.closes, tz)}, "
                       f"status: {p.status or 'tidak ada'})")
        return out or ["Tidak ada presensi yang sedang atau akan dibuka."]
    rows = []
    for r in records.values():
        dl = _dt(r.get("due") or r.get("closes") or r.get("cutoff"))
        if not dl or is_done(r):
            continue
        if now - timedelta(hours=24) <= dl <= now + timedelta(days=cfg.lookahead_days):
            rows.append((dl, r))
    for dl, r in sorted(rows, key=lambda x: x[0]):
        out.append(f"{fmt_when(dl, tz)}  {el_label(r)}  ({fmt_left(dl - now)})")
    return out or [f"Tidak ada tenggat dalam {cfg.lookahead_days} hari ke depan."]


def _msg(e: Exception) -> str:
    return str(e) if isinstance(e, (CaptchaRequired, LoginFailed)) else f"{type(e).__name__}: {e}"


def collect(cfg: Config, sess: SafeSession, log, now: datetime, only: str | None = None,
            save_login_page: str | None = None, saved_signin: bool = False):
    results: dict[str, tuple[dict, str]] = {}
    errors: list[str] = []

    if cfg.check_presensi and only in (None, "presensi"):
        try:
            if not (cfg.has_login or saved_signin):
                raise LoginFailed("presensi memerlukan sesi aktif. Jalankan `python check.py --login`")
            items = presensi.fetch_presensi(sess, cfg.portal_base, cfg.username, cfg.password, cfg.tz,
                                            save_login_page, log, cfg.delay)
            recs = {p.key: p.as_record(now) for p in items}
            classes = len({r["class_id"] for r in recs.values()})
            results["presensi"] = (recs, f"{classes} kelas, {len(recs)} pertemuan", set())
        except Exception as e:
            errors.append(f"Presensi: {_msg(e)}")
            log(f"presensi failed: {_msg(e)}")

    if cfg.check_elearning and only in (None, "elearning"):
        source = cfg.elearning_source
        if source == "auto":
            source = "courses" if (cfg.has_login or saved_signin) else ("calendar" if cfg.ical_url else "none")
        if source == "courses":
            try:
                found = moodle.scan_all(sess, cfg.elearning_base, cfg.username, cfg.password, cfg.tz, log,
                                        save_login_page, cfg.courses_scope, cfg.delay)
                recs = {a.key: a.as_record() for c in found for a in c.activities}
                bad = [c for c in found if c.failed]
                summary = f"{len(found)} mata kuliah, {len(recs)} aktivitas"
                if bad:
                    summary += f"; {len(bad)} mata kuliah gagal dibaca sehingga data sebelumnya dipertahankan"
                    errors.append("Moodle: gagal membaca " + ", ".join(c.name for c in bad) + " (lihat catatan)")
                results["elearning-courses"] = (recs, summary, {c.id for c in bad})
            except Exception as e:
                errors.append(f"Moodle: {_msg(e)}")
                log(f"e-learning scan failed: {_msg(e)}")
                if cfg.ical_url:
                    log("falling back to the calendar link")
                    source = "calendar"
        if source == "calendar":
            try:
                items = elearning.fetch_ics(cfg.ical_url, sess, cfg.tz)
                log(f"calendar link: {len(items)} events")
                recs = {}
                for d in items:
                    log(f"  {d.due.isoformat()} {d.course!r} {d.title!r}")
                    recs[f"cal:{d.uid or d.title}"] = {"title": d.title, "course": d.course,
                                                        "due": d.due.isoformat(), "url": d.url}
                results["elearning-calendar"] = (recs, f"{len(recs)} agenda kalender", set())
            except Exception as e:
                errors.append(f"Kalender Moodle: {_msg(e)}")
        if source == "none":
            errors.append("Moodle: jalankan `python check.py --login` untuk masuk atau atur ELEARNING_ICAL_URL di .env")

    return results, errors


AREA_TITLES = {"elearning-courses": "MOODLE", "elearning-calendar": "MOODLE (tautan kalender)",
               "presensi": "PRESENSI (Portal Akademik)"}


CARRY_FIELDS = ("opens", "due", "closes", "cutoff", "submission", "grading")


def carry_over(old: dict, recs: dict, keep_courses: set) -> None:
    for key, rec in old.items():
        if rec.get("course_id") in keep_courses and key not in recs:
            recs[key] = rec
    for key, rec in recs.items():
        if not rec.get("page_read") and rec.get("modtype") in moodle.DATED_MODS and key in old:
            for f in CARRY_FIELDS:
                rec[f] = old[key].get(f, "")


def compare_and_save(results: dict, store: Store, now: datetime, log):
    out = {}
    for name, (recs, summary, keep_courses) in results.items():
        old, saved_at = store.load(name)
        if name == "elearning-courses":
            carry_over(old, recs, keep_courses)
        if name == "presensi":
            changes = diff("presensi", old, recs, PR_FIELDS, pr_label)
        elif name == "elearning-calendar":
            changes = diff("elearning", old, recs, CAL_FIELDS, el_label)
        else:
            changes = diff("elearning", old, recs, EL_FIELDS, el_label)
        first = saved_at is None
        log(f"{name}: {summary}; " + ("first run, saved as the starting point" if first
                                      else f"{len(changes)} changes since {saved_at}"))
        if not first:
            for c in changes:
                log(f"  {c.line()}")
            store.append_changes(changes, now)
        store.save(name, recs, now)
        out[name] = (None if first else changes, saved_at, summary, recs)
    return out


def render(compared: dict, errors: list[str], cfg: Config, now: datetime, show_all: bool = False,
           log_path: Path | None = None) -> str:
    tz = cfg.tz
    lines = [f"Saka, {fmt_when(now, tz)} ({cfg.tz_name})", ""]
    for name in ("presensi", "elearning-courses", "elearning-calendar"):
        if name not in compared:
            continue
        changes, prev, summary, recs = compared[name]
        area = "presensi" if name == "presensi" else "elearning"
        if changes is None:
            lines.append(f"{AREA_TITLES[name]}: pemeriksaan pertama ({summary}). Data tersimpan. Pemeriksaan berikutnya hanya menampilkan perubahan.")
            lines += ["  " + l for l in current_lines(area, recs, cfg, now)]
        else:
            when = fmt_when(datetime.fromisoformat(prev), tz) if prev else "?"
            if changes:
                n = len(changes)
                lines.append(f"{AREA_TITLES[name]}: {n} perubahan sejak {when}")
                order = {"new": 0, "changed": 1, "removed": 2}
                for c in sorted(changes, key=lambda c: (order[c.kind], c.label)):
                    lines.append("  " + change_line(c, tz))
            else:
                lines.append(f"{AREA_TITLES[name]}: tidak ada perubahan sejak {when} ({summary})")
            if show_all:
                lines.append("  -- agenda mendatang --")
                lines += ["  " + l for l in current_lines(area, recs, cfg, now)]
        lines.append("")
    for e in errors:
        lines.append(f"! {e}")
    if log_path:
        lines.append(f"Catatan lengkap: {log_path}")
    return "\n".join(lines).rstrip() + "\n"


def notifications(compared: dict, cfg: Config, now: datetime, sent: dict) -> list[tuple[str, str]]:
    out = []
    tz = cfg.tz
    for name, (changes, _prev, _s, recs) in compared.items():
        for c in changes or []:
            r = c.record or {}
            if c.area == "presensi" and c.field == "window" and c.new == "open":
                until = f" hingga {fmt_when(_dt(r['closes']), tz)}" if r.get("closes") else ""
                out.append(("Presensi dibuka", f"{c.label}{until}"))
            elif c.area == "elearning" and c.kind == "new" and (r.get("due") or r.get("closes")):
                out.append(("Tenggat baru", f"{c.label}, tenggat {fmt_when(_dt(r.get('due') or r.get('closes')), tz)}"))
            elif c.area == "elearning" and c.field in ("due", "closes") and c.new:
                out.append(("Tenggat berubah", f"{c.label}: kini {fmt_when(_dt(c.new), tz)}"))
        if not name.startswith("elearning"):
            continue
        for key, r in recs.items():
            dl = _dt(r.get("due") or r.get("closes") or r.get("cutoff"))
            if not dl or is_done(r):
                continue
            left = dl - now
            for stage, limit in (("3h", timedelta(hours=3)), (f"{cfg.notify_hours}h", timedelta(hours=cfg.notify_hours))):
                if timedelta(0) <= left <= limit:
                    skey = f"{key}:{dl.isoformat()}"
                    if not notify.already_sent(sent, skey, stage):
                        out.append((f"Tenggat {fmt_left(left)}", el_label(r)))
                        notify.mark_sent(sent, skey, stage)
                        notify.mark_sent(sent, skey, f"{cfg.notify_hours}h")
                    break
    return out


def demo_results(cfg: Config, now: datetime, second: bool) -> dict:
    tz = cfg.tz
    course = moodle.Course(id="549", name="Visualisasi Data", url="")
    acts, _ = moodle.parse_course_page((FIXTURES / "course_page.html").read_text(encoding="utf-8"), course,
                                       cfg.elearning_base)
    pages = {"12266": "assign_submitted.html", "13001": "assign_open.html", "13002": "quiz_id.html",
             "13003": "forum_plain.html"}
    for a in acts:
        if a.cmid in pages:
            moodle.parse_activity_page((FIXTURES / pages[a.cmid]).read_text(encoding="utf-8"), a, tz)
    if second:
        for a in acts:
            if a.cmid == "13001":
                a.due = datetime(2026, 12, 18, 8, 0, tzinfo=tz).isoformat()
        acts.append(moodle.Activity(cmid="13010", course_id="549", course="Visualisasi Data", section="UAS",
                                    modtype="assign", name="Poster A3", url="",
                                    due=datetime(2026, 12, 16, 23, 59, tzinfo=tz).isoformat()))
    el = {a.key: a.as_record() for a in acts}
    pres = presensi.parse_meetings(json.loads((FIXTURES / "presensi_grid.json").read_text(encoding="utf-8")),
                                   "Manajemen Proyek TI", tz, "552010001403")
    if not second:
        for p in pres:
            p.can_fill = False
    pr = {p.key: p.as_record(now) for p in pres}
    return {"elearning-courses": (el, f"1 mata kuliah, {len(el)} aktivitas", set()),
            "presensi": (pr, f"1 kelas, {len(pr)} pertemuan", set())}


def safe_error(error):
    if "--login" in error:
        return "Masuk kembali ke SIMARI, lalu ulangi pemeriksaan."
    if error.startswith(("Pengiriman ke Discord", "Notifikasi komputer", "Gagal membuka Portal", "Status Hadir belum terverifikasi")):
        return error
    area = error.split(":", 1)[0]
    return (area if area in ("Moodle", "Presensi", "Kalender Moodle") else "Pemeriksaan") + " belum lengkap. Lihat catatan lokal."


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(add_help=False, description="Periksa Moodle ULM dan presensi di Portal Akademik. "
                                             "Tampilkan perubahan sejak pemeriksaan terakhir.")
    options = ap.add_argument_group("Pilihan")
    options.add_argument("-h", "--help", action="help", help="tampilkan bantuan dan keluar")
    options.add_argument("--env", default=str(HERE / ".env"), help="lokasi .env (bawaan: di sebelah check.py)")
    options.add_argument("--days", type=int, help="jumlah hari untuk agenda mendatang (bawaan: LOOKAHEAD_DAYS atau 14)")
    options.add_argument("--only", choices=["elearning", "presensi"], help="periksa satu layanan saja")
    options.add_argument("--all", action="store_true", help="sertakan agenda mendatang")
    options.add_argument("--notify", action="store_true", help="tampilkan notifikasi komputer")
    options.add_argument("--json", action="store_true", help="tampilkan hasil dalam format JSON")
    options.add_argument("--demo", action="store_true", help="jalankan dua pemeriksaan dengan data contoh tanpa masuk atau terhubung ke internet")
    options.add_argument("--login", action="store_true",
                    help="masuk secara manual ke SIMARI di peramban dan simpan sesi")
    options.add_argument("--forget-login", action="store_true", help="hapus sesi tersimpan")
    options.add_argument("--save-login-page", metavar="BERKAS",
                    help="simpan halaman masuk SIMARI di lokasi ini untuk menelusuri kendala")
    args = ap.parse_args(argv)

    cfg = load_config(args.env)
    if args.days:
        cfg.lookahead_days = args.days
    if args.notify:
        cfg.notify = True
    tz = cfg.tz

    if args.demo:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "state", Path(tmp) / "logs")
            runs = (datetime(2026, 12, 15, 9, 0, tzinfo=tz), datetime(2026, 12, 15, 11, 30, tzinfo=tz))
            for i, now in enumerate(runs):
                log = store.new_run_log(now)
                compared = compare_and_save(demo_results(cfg, now, second=bool(i)), store, now, log)
                log.close()
                print(f"===== pemeriksaan contoh {i + 1} =====")
                print(render(compared, [], cfg, now, args.all))
                if cfg.notify:
                    for t, m in notifications(compared, cfg, now, {}):
                        print(f"[contoh notifikasi] {t}: {m}")
        return 0

    now = datetime.now(tz)
    store = Store(Path(cfg.state_dir) if cfg.state_dir else HERE / "state",
                  Path(cfg.log_dir) if cfg.log_dir else HERE / "logs", cfg.keep_logs)
    session_path = store.state_dir / "session.json"

    if args.forget_login:
        for p in (session_path,):
            if p.exists():
                p.unlink()
        print("Sesi tersimpan dihapus. Profil peramban berada di "
              f"{store.state_dir / 'browser-profile'}. Hapus juga folder tersebut untuk keluar dari peramban.")
        return 0
    if args.login:
        return run_login(cfg, store, session_path)

    log = store.new_run_log(now)
    log(f"run started; days ahead={cfg.lookahead_days}; e-learning source={cfg.elearning_source}")
    sess = SafeSession()
    info = saved_session.load_into(sess, session_path)
    if info:
        log(f"using the saved sign-in from {info.get('saved_at')} ({info['loaded']} cookies)")
    if cfg.has_login:
        def renew(start_url):
            nonlocal info
            from .browser_login import automatic_login
            log("SIMARI requested sign-in. Trying the browser once.")
            try:
                automatic_login(start_url, cfg.username, cfg.password, session_path, log)
                info = saved_session.load_into(sess, session_path)
                if not info or not info["loaded"]:
                    raise LoginFailed("No session cookies.")
            except Exception as exc:
                raise LoginFailed(f"Gagal masuk secara otomatis ({type(exc).__name__}). "
                                  "Jalankan `python check.py --login`.") from None
        sess.browser_signin = renew
    try:
        results, errors = collect(cfg, sess, log, now, args.only, args.save_login_page, bool(info))
        from .checkin import attempt
        attempt(results, sess, cfg, store.state_dir, errors, log)
        compared = compare_and_save(results, store, now, log)
        from .automation import dispatch, read, write
        dispatch(compared, cfg, now, store.state_dir, Path(args.env), errors)
        history = store.state_dir / "history.json"
        row = {"time": now.isoformat(), "summary": [v[2] for v in compared.values()],
               "changes": sum(len(v[0] or []) for v in compared.values()),
               "errors": list(dict.fromkeys(safe_error(e) for e in errors))}
        write(history, [row] + read(history, [])[:99])
        for e in errors:
            log(f"error: {e}")
        if info:
            saved_session.save_back(sess, session_path, info)
    finally:
        log.close()

    if args.json:
        print(json.dumps({
            "checked_at": now.isoformat(),
            "areas": {name: {"first_run": ch is None, "previous_check": prev, "summary": summ,
                             "changes": [{"kind": c.kind, "label": c.label, "field": c.field, "old": c.old,
                                          "new": c.new} for c in ch or []]}
                      for name, (ch, prev, summ, _r) in compared.items()},
            "errors": errors,
            "log": str(log.path),
        }, indent=2, ensure_ascii=False, default=str))
    else:
        print(render(compared, errors, cfg, now, args.all, log.path), end="")

    return 1 if errors else 0


def run_login(cfg: Config, store: Store, session_path: Path) -> int:
    from .browser_login import browser_login
    try:
        start = elearning.saml_start_url(SafeSession(), cfg.elearning_base)
    except Exception:
        start = f"{cfg.elearning_base}/auth/saml2/login.php?wants&passive=off"
    portal = f"{cfg.portal_base}/saml/initLogin" if cfg.check_presensi else None
    try:
        browser_login(start, urlparse(cfg.elearning_base).netloc, portal, urlparse(cfg.portal_base).netloc,
                session_path, store.state_dir / "browser-profile",
                username=cfg.username, password=cfg.password)
    except Exception as e:
        print(f"! {e}")
        return 1
    print("Selesai. Jalankan `python check.py` untuk menggunakan sesi ini hingga kedaluwarsa.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
