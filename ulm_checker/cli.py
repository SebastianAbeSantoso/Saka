"""Command line entry: python check.py [options]

Each run:
  1. reads everything (every course in e-learning, every class's presensi list),
     writing each step to logs/run-<time>.log,
  2. compares it with the previous run saved in state/,
  3. prints only what changed (the first run prints what's coming up instead),
  4. saves this run as the new comparison point.
"""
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
from .tracker import Change, Store, diff, fmt_val

HERE = Path(__file__).resolve().parent.parent
FIXTURES = HERE / "tests" / "fixtures"

DAYS_ID = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]

EL_FIELDS = ["name", "section", "modtype", "opens", "due", "closes", "cutoff", "submission", "grading", "completion"]
CAL_FIELDS = ["title", "course", "due"]
PR_FIELDS = ["window", "status", "opens", "closes"]  # can_fill already shows in window

FIELD_NAMES = {"window": "presensi", "can_fill": "can fill in", "due": "due date", "opens": "opens",
               "closes": "closes", "cutoff": "cut-off", "submission": "submission", "grading": "grading",
               "completion": "completion", "name": "name", "section": "section", "status": "status",
               "modtype": "type", "title": "title", "course": "course"}

DONE_SUBMISSION = ("submitted", "terkirim", "sudah dikumpulkan", "dikirim untuk dinilai")


# ---------------------------------------------------------------- formatting

def fmt_when(dt: datetime, tz) -> str:
    d = dt.astimezone(tz)
    return f"{DAYS_ID[d.weekday()]} {d:%d %b %H:%M}"


def fmt_left(delta: timedelta) -> str:
    secs = int(delta.total_seconds())
    if secs < 0:
        return "overdue"
    days, rem = divmod(secs, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    if days:
        return f"{days}d {hours}h left"
    if hours:
        return f"{hours}h {mins}m left"
    return f"{mins}m left"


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
            bits.append(r["modtype"])
        dl = r.get("due") or r.get("closes") or r.get("cutoff")
        if dl and c.area == "elearning":
            bits.append(f"due {fmt_when(_dt(dl), tz)}")
        if c.area == "presensi":
            bits.append(r.get("window", ""))
            if r.get("opens"):
                bits.append(f"{fmt_when(_dt(r['opens']), tz)} to "
                            f"{fmt_when(_dt(r['closes']), tz) if r.get('closes') else '?'}")
        if r.get("submission"):
            bits.append(r["submission"])
        bits = [b for b in bits if b]
        return f"NEW      {c.label}" + (f" ({', '.join(bits)})" if bits else "")
    if c.kind == "removed":
        return f"REMOVED  {c.label}"
    extra = ""
    if c.field == "window" and c.new == "open" and r.get("closes"):
        extra = f" (until {fmt_when(_dt(r['closes']), tz)})"
    return f"CHANGED  {c.label}: {FIELD_NAMES.get(c.field, c.field)} {fmt_val(c.old)} -> {fmt_val(c.new)}{extra}"


def is_done(r: dict) -> bool:
    sub = (r.get("submission") or "").lower()
    if any(w in sub for w in DONE_SUBMISSION):
        return True
    return r.get("completion") == "done" and r.get("modtype") != "quiz"


def current_lines(area: str, records: dict, cfg: Config, now: datetime) -> list[str]:
    """What's coming up, used for the first run and for --all."""
    tz, out = cfg.tz, []
    if area == "presensi":
        items = [PresensiItem.from_record(r) for r in records.values()]
        for p in sorted((p for p in items if p.state(now) == "open"), key=lambda p: p.closes or now):
            until = f" until {fmt_when(p.closes, tz)} ({fmt_left(p.closes - now)})" if p.closes else ""
            out.append(f"OPEN NOW  {p.course}, {p.meeting}{until}")
        ups = sorted((p for p in items if p.state(now) == "upcoming" and p.opens
                      and p.opens <= now + timedelta(days=cfg.lookahead_days)), key=lambda p: p.opens)
        for p in ups[:15]:
            out.append(f"opens     {p.course}, {p.meeting}: {fmt_when(p.opens, tz)} to "
                       f"{fmt_when(p.closes, tz) if p.closes else '?'}")
        missed = (p for p in items if p.state(now) == "missed" and p.closes and p.closes >= now - timedelta(days=14))
        for p in sorted(missed, key=lambda p: p.closes, reverse=True):
            out.append(f"missed?   {p.course}, {p.meeting} (closed {fmt_when(p.closes, tz)}, "
                       f"status: {p.status or 'none'})")
        return out or ["Nothing open or coming up."]
    rows = []
    for r in records.values():
        dl = _dt(r.get("due") or r.get("closes") or r.get("cutoff"))
        if not dl or is_done(r):
            continue
        if now - timedelta(hours=24) <= dl <= now + timedelta(days=cfg.lookahead_days):
            rows.append((dl, r))
    for dl, r in sorted(rows, key=lambda x: x[0]):
        out.append(f"{fmt_when(dl, tz)}  {el_label(r)}  ({fmt_left(dl - now)})")
    return out or [f"Nothing due in the next {cfg.lookahead_days} days."]


# ---------------------------------------------------------------- reading everything

def _msg(e: Exception) -> str:
    return str(e) if isinstance(e, (CaptchaRequired, LoginFailed)) else f"{type(e).__name__}: {e}"


def collect(cfg: Config, sess: SafeSession, log, now: datetime, only: str | None = None,
            save_login_page: str | None = None, saved_signin: bool = False):
    """Returns ({state_name: (records, summary)}, errors). An area that failed is
    left out, so its saved snapshot stays as it was."""
    results: dict[str, tuple[dict, str]] = {}
    errors: list[str] = []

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
                summary = f"{len(found)} courses, {len(recs)} activities read"
                if bad:
                    summary += f"; {len(bad)} course(s) couldn't be read and kept from last time"
                    errors.append("E-learning: couldn't read " + ", ".join(c.name for c in bad) + " (see the log)")
                results["elearning-courses"] = (recs, summary, {c.id for c in bad})
            except Exception as e:
                errors.append(f"E-learning: {_msg(e)}")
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
                results["elearning-calendar"] = (recs, f"{len(recs)} calendar events read", set())
            except Exception as e:
                errors.append(f"E-learning calendar: {_msg(e)}")
        if source == "none":
            errors.append("E-learning: run `python check.py --login` to sign in, or set ELEARNING_ICAL_URL in .env")

    if cfg.check_presensi and only in (None, "presensi"):
        try:
            if not (cfg.has_login or saved_signin):
                raise LoginFailed("presensi needs a sign-in: run `python check.py --login`")
            items = presensi.fetch_presensi(sess, cfg.portal_base, cfg.username, cfg.password, cfg.tz,
                                            save_login_page, log, cfg.delay)
            recs = {p.key: p.as_record(now) for p in items}
            classes = len({r["class_id"] for r in recs.values()})
            results["presensi"] = (recs, f"{classes} classes, {len(recs)} meetings read", set())
        except Exception as e:
            errors.append(f"Presensi: {_msg(e)}")
            log(f"presensi failed: {_msg(e)}")
    return results, errors


AREA_TITLES = {"elearning-courses": "E-LEARNING", "elearning-calendar": "E-LEARNING (calendar link)",
               "presensi": "PRESENSI (Portal Akademik)"}


CARRY_FIELDS = ("opens", "due", "closes", "cutoff", "submission", "grading")


def carry_over(old: dict, recs: dict, keep_courses: set) -> None:
    """Don't report things as removed or blanked just because a page failed to load:
    keep last run's records for courses that couldn't be read, and last run's dates
    for activities whose own page couldn't be read."""
    for key, rec in old.items():
        if rec.get("course_id") in keep_courses and key not in recs:
            recs[key] = rec
    for key, rec in recs.items():
        if not rec.get("page_read") and rec.get("modtype") in moodle.DATED_MODS and key in old:
            for f in CARRY_FIELDS:
                rec[f] = old[key].get(f, "")


def compare_and_save(results: dict, store: Store, now: datetime, log):
    """Returns {name: (changes, or None on the first run; previous check time; summary; records)}."""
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
    lines = [f"ULM checker, {fmt_when(now, tz)} ({cfg.tz_name})", ""]
    for name in ("presensi", "elearning-courses", "elearning-calendar"):
        if name not in compared:
            continue
        changes, prev, summary, recs = compared[name]
        area = "presensi" if name == "presensi" else "elearning"
        if changes is None:
            lines.append(f"{AREA_TITLES[name]}: first check ({summary}). Saved; next runs show only changes.")
            lines += ["  " + l for l in current_lines(area, recs, cfg, now)]
        else:
            when = fmt_when(datetime.fromisoformat(prev), tz) if prev else "?"
            if changes:
                n = len(changes)
                lines.append(f"{AREA_TITLES[name]}: {n} change{'s' if n != 1 else ''} since {when}")
                order = {"new": 0, "changed": 1, "removed": 2}
                for c in sorted(changes, key=lambda c: (order[c.kind], c.label)):
                    lines.append("  " + change_line(c, tz))
            else:
                lines.append(f"{AREA_TITLES[name]}: no changes since {when} ({summary})")
            if show_all:
                lines.append("  -- everything coming up --")
                lines += ["  " + l for l in current_lines(area, recs, cfg, now)]
        lines.append("")
    for e in errors:
        lines.append(f"! {e}")
    if log_path:
        lines.append(f"Full log: {log_path}")
    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------- notifications

def notifications(compared: dict, cfg: Config, now: datetime, sent: dict) -> list[tuple[str, str]]:
    out = []
    tz = cfg.tz
    for name, (changes, _prev, _s, recs) in compared.items():
        for c in changes or []:
            r = c.record or {}
            if c.area == "presensi" and c.field == "window" and c.new == "open":
                until = f" until {fmt_when(_dt(r['closes']), tz)}" if r.get("closes") else ""
                out.append(("Presensi is open", f"{c.label}{until}"))
            elif c.area == "elearning" and c.kind == "new" and (r.get("due") or r.get("closes")):
                out.append(("New deadline", f"{c.label}, due {fmt_when(_dt(r.get('due') or r.get('closes')), tz)}"))
            elif c.area == "elearning" and c.field in ("due", "closes") and c.new:
                out.append(("Deadline moved", f"{c.label}: now {fmt_when(_dt(c.new), tz)}"))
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
                        out.append((f"Due in {fmt_left(left).replace(' left', '')}", el_label(r)))
                        notify.mark_sent(sent, skey, stage)
                        notify.mark_sent(sent, skey, f"{cfg.notify_hours}h")
                    break
    return out


# ---------------------------------------------------------------- demo (sample data)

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
    if second:  # pretend the lecturer moved the UAS deadline and added a task
        for a in acts:
            if a.cmid == "13001":
                a.due = datetime(2026, 12, 18, 8, 0, tzinfo=tz).isoformat()
        acts.append(moodle.Activity(cmid="13010", course_id="549", course="Visualisasi Data", section="UAS",
                                    modtype="assign", name="Poster A3", url="",
                                    due=datetime(2026, 12, 16, 23, 59, tzinfo=tz).isoformat()))
    el = {a.key: a.as_record() for a in acts}
    pres = presensi.parse_meetings(json.loads((FIXTURES / "presensi_grid.json").read_text(encoding="utf-8")),
                                   "Manajemen Proyek TI", tz, "552010001403")
    if not second:  # at 09:00 the lecturer hasn't opened today's presensi yet
        for p in pres:
            p.can_fill = False
    pr = {p.key: p.as_record(now) for p in pres}
    return {"elearning-courses": (el, f"1 course, {len(el)} activities read", set()),
            "presensi": (pr, f"1 class, {len(pr)} meetings read", set())}


# ---------------------------------------------------------------- main

def safe_error(error):
    if "--login" in error:
        return "SIMARI needs attention. Choose Sign in and run the check again."
    if error.startswith(("Discord delivery", "Desktop alerts", "Could not open Portal", "Hadir unverified")):
        return error
    area = error.split(":", 1)[0]
    return (area if area in ("E-learning", "Presensi", "E-learning calendar") else "Check") + " incomplete. See the local run log."


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check ULM e-learning and Portal Akademik presensi, and report "
                                             "what changed since the last run.")
    ap.add_argument("--env", default=str(HERE / ".env"), help="path to your .env (default: next to check.py)")
    ap.add_argument("--days", type=int, help="days ahead for the 'coming up' list (default LOOKAHEAD_DAYS or 14)")
    ap.add_argument("--only", choices=["elearning", "presensi"], help="check just one of the two")
    ap.add_argument("--all", action="store_true", help="also list everything coming up, not just changes")
    ap.add_argument("--notify", action="store_true", help="also show desktop notifications")
    ap.add_argument("--json", action="store_true", help="print JSON instead of text")
    ap.add_argument("--demo", action="store_true", help="two runs on sample data, no login, no network")
    ap.add_argument("--login", action="store_true",
                    help="open a browser window, sign in to SIMARI yourself, and save that sign-in for later runs")
    ap.add_argument("--forget-login", action="store_true", help="delete the saved sign-in")
    ap.add_argument("--save-login-page", metavar="FILE",
                    help="if SIMARI shows its login form, save that page here (helps fix login trouble)")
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
                print(f"===== demo run {i + 1} =====")
                print(render(compared, [], cfg, now, args.all))
                if cfg.notify:
                    for t, m in notifications(compared, cfg, now, {}):
                        print(f"[would notify] {t}: {m}")
        return 0

    now = datetime.now(tz)
    store = Store(Path(cfg.state_dir) if cfg.state_dir else HERE / "state",
                  Path(cfg.log_dir) if cfg.log_dir else HERE / "logs", cfg.keep_logs)
    session_path = store.state_dir / "session.json"

    if args.forget_login:
        for p in (session_path,):
            if p.exists():
                p.unlink()
        print("Deleted the saved sign-in. The browser window's own profile is in "
              f"{store.state_dir / 'browser-profile'}; delete that folder too to sign out there.")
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
                # Playwright errors can include field values and private SAML URLs.
                raise LoginFailed(f"Automatic sign-in failed ({type(exc).__name__}). "
                                  "Run `python check.py --login`.") from None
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
                      session_path, store.state_dir / "browser-profile")
    except Exception as e:
        print(f"! {e}")
        return 1
    print("Done. Run `python check.py` now; it uses this sign-in until it expires.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
