"""Start the local dashboard with python dashboard.py."""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import threading
import webbrowser
from importlib.util import find_spec
from collections import deque
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ulm_checker import automation as auto, checkin
from ulm_checker.cli import Config, demo_results, is_done, load_config
from ulm_checker.tracker import Store

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".env"
SITE = ROOT / "ui"
FIELDS = dict(CHECK_ELEARNING="check_elearning", CHECK_PRESENSI="check_presensi",
              ELEARNING_SOURCE="elearning_source", COURSES="courses_scope",
              NOTIFY="notify", NOTIFY_HOURS="notify_hours", LOOKAHEAD_DAYS="lookahead_days")
CHOICES = dict(presensi_interval=[0, 5, 10, 15, 30, 60], interval=[5, 10, 15, 30, 60, 120, 180, 360], start=range(24), stop=range(1, 25),
               ELEARNING_SOURCE=["auto", "calendar", "courses"], COURSES=["inprogress", "all"],
               NOTIFY_HOURS=range(1, 169), LOOKAHEAD_DAYS=range(1, 181))


def settings(cfg, folder):
    opts = auto.preferences(folder)
    opts.update({k: getattr(cfg, v) for k, v in FIELDS.items()})
    return opts


def save_settings(data, folder):
    opts = settings(load_config(ENV), folder)
    for k, v in data.items():
        if k in auto.SECRET:
            if v is not None and (not isinstance(v, str) or len(v) > 4096 or any(
                    c in v for c in "\r\n\0\v\f\x1c\x1d\x1e\x85\u2028\u2029")):
                raise ValueError("Invalid secret value")
        elif k not in opts or type(opts[k]) is not type(v) or k in CHOICES and v not in CHOICES[k]:
            raise ValueError("Invalid option: " + k[:40])
        else:
            opts[k] = v
    if opts["start"] >= opts["stop"]:
        raise ValueError("End time must be later than start time.")
    if ("start" in data or "stop" in data) and "windows" not in data:
        opts["windows"] = [[opts["start"] * 60, opts["stop"] * 60]]
        opts["restrict_hours"] = True
    days = opts["days"]
    if (not days or any(type(d) is not int or not 0 <= d <= 6 for d in days)
            or len(set(days)) != len(days)):
        raise ValueError("Choose at least one day of the week.")
    windows = opts["windows"]
    if not windows or any(not isinstance(w, list) or len(w) != 2
                          or any(type(t) is not int for t in w)
                          or not 0 <= w[0] < w[1] <= 1440 for w in windows):
        raise ValueError("Choose a start and a later end for every schedule. Split overnight slots at midnight.")
    windows.sort()
    if any(a[1] > b[0] for a, b in zip(windows, windows[1:])):
        raise ValueError("Schedules overlap. Adjust the start or end time.")
    if not opts["CHECK_PRESENSI"]:
        opts["auto_hadir"] = False
    if not (opts["CHECK_ELEARNING"] or opts["CHECK_PRESENSI"]):
        raise ValueError("Select at least one service.")
    values = auto.secrets(ENV)
    values.update({k: data[k] or "" for k in auto.SECRET if k in data and k not in os.environ})
    webhook = values["DISCORD_WEBHOOK_URL"]
    if (opts["discord"] or webhook) and not auto.WEBHOOK.fullmatch(webhook):
        raise ValueError("Enter a discord.com channel webhook or switch off Discord and remove the URL.")
    calendar = values["ELEARNING_ICAL_URL"]
    if calendar and not calendar.startswith("https://elearning.ulm.ac.id/"):
        raise ValueError("Use your HTTPS e-learning ULM calendar export link.")
    if opts["ELEARNING_SOURCE"] == "calendar" and not calendar:
        raise ValueError("Calendar mode needs the export link.")
    updates = {k: str(int(opts[k]) if isinstance(opts[k], bool) else opts[k]) for k in FIELDS}
    updates.update({k: '"' + (data[k] or "") + '"' for k in auto.SECRET if k in data})
    lines = ENV.read_text(encoding="utf-8-sig").splitlines() if ENV.exists() else []
    lines = [s for s in lines if s.partition("=")[0].strip().removeprefix("export ").strip() not in updates]
    temp = ENV.with_suffix(".new")
    with open(temp, "w", encoding="utf8") as f:
        temp.chmod(0o600)
        f.write("\n".join(lines + [f"{k}={v}" for k, v in updates.items()]) + "\n")
    temp.replace(ENV)
    auto.write(folder / "automation.json", {k: opts[k] for k in auto.DEFAULTS})
    if not opts["auto_hadir"] or any(k in data for k in ("SIMARI_USERNAME", "SIMARI_PASSWORD")):
        (folder / "confirmed.json").unlink(missing_ok=True)
    if not opts["discord"] or "DISCORD_WEBHOOK_URL" in data:
        path = folder / "actions.json"
        actions = auto.read(path, {})
        actions.pop("pending", None)
        auto.write(path, actions)


def slots(day, prefs):
    if not prefs["schedule"] or prefs["weekdays"] and day.weekday() not in prefs["days"]:
        return []
    return prefs["windows"] if prefs["restrict_hours"] else [[0, 1440]]


def next_run(now, prefs):
    for offset in range(8):
        day = (now + timedelta(days=offset)).replace(hour=0, minute=0, second=0, microsecond=0)
        for start, stop in slots(day, prefs):
            for minute in range(start, stop, prefs["interval"]):
                slot = day + timedelta(minutes=minute)
                if slot > now:
                    return slot


def next_job(now, prefs):
    regular = next_run(now, prefs)
    interval = prefs["presensi_interval"]
    if regular and prefs["CHECK_PRESENSI"] and interval and interval < prefs["interval"]:
        extra = next_run(now, {**prefs, "interval": interval})
        if extra < regular:
            return extra, "presensi"
    return regular, "check"


def changes(folder):
    path = folder / "changes.jsonl"
    rows = []
    if path.exists():
        with path.open(encoding="utf8") as f:
            for line in reversed(deque(f, 150)):
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    pass
    return rows


class App:
    def __init__(self):
        cfg = load_config(ENV)
        self.store = Store(cfg.state_dir or ROOT / "state", cfg.log_dir or ROOT / "logs")
        self.folder = self.store.state_dir
        self.lock = threading.RLock()
        self.busy = self.message = ""
        self.due, self.job = next_job(datetime.now(cfg.tz), settings(cfg, self.folder))
        self.paused = False
        self.next_confirmation_check = None

    def report(self, demo=False):
        cfg = load_config(ENV)
        now = datetime.now(cfg.tz)
        prefs = settings(cfg, self.folder)
        folder = self.folder
        if demo:
            now = datetime(2026, 12, 15, 11, 30, tzinfo=cfg.tz)
            samples = demo_results(cfg, now, True)
            el, pr = [x[0] for x in samples.values()]
            eat = pat = now.isoformat()
            source = "Courses"
            news = [dict(kind="new", label="Visualisasi Data · Poster A3", at=eat),
                    dict(kind="changed", label="UAS VISDAT", field="due", old="2026-12-17T08:00:00+08:00",
                         new="2026-12-18T08:00:00+08:00", at=eat)]
            history = [dict(time=eat, summary=[x[1] for x in samples.values()], changes=2, errors=[])]
        else:
            el, eat = self.store.load("elearning-courses")
            cal, cat = self.store.load("elearning-calendar")
            source = "Courses"
            if cat and (not eat or cat > eat):
                el, eat, source = cal, cat, "Calendar"
            pr, pat = self.store.load("presensi")
            news = changes(self.store.log_dir)
            history = auto.read(folder / "history.json", [])
        for r in el.values():
            r["done"] = is_done(r)
        confirmation = checkin.confirmed(folder, now)
        for key, r in pr.items():
            if not demo and prefs["auto_hadir"] and prefs["CHECK_PRESENSI"] and checkin.eligible(key, r, now):
                r["checkin_key"] = key
                token = checkin.identity(key, r)
                r["confirmed"] = token == confirmation
                r["attempted"] = (folder / ("attempt-" + token)).exists()
            if r["window"] == "open" and r["closes"] and datetime.fromisoformat(r["closes"]) < now:
                r["window"] = "recheck"
        return dict(courseParser=find_spec("bs4") is not None or find_spec("lxml") is not None,
                    diagnostics=None if demo else auto.read(folder / "controls.json", None),
                    now=now.isoformat(), zone=cfg.tz_name, courses=list(el.values()), meetings=list(pr.values()),
                    courseTime=eat, meetingTime=pat, source=source, changes=news, history=history,
                    prefs=prefs, configured={k: bool(v) for k, v in auto.secrets(ENV).items()},
                    locked=[k for k in (*auto.SECRET, *FIELDS) if k in os.environ],
                    saved=(folder / "session.json").exists(), busy=self.busy, message=self.message,
                    job=self.job, due=self.due.isoformat() if self.due else None, paused=self.paused)

    def run(self, job):
        message = "Action failed. Check your installation and local logs."
        try:
            if job == "test":
                ok = auto.send_discord(auto.secrets(ENV)["DISCORD_WEBHOOK_URL"], "ULM checker · Test notification")
                message = "Discord test delivered." if ok else "Discord test failed. Check the saved webhook."
            else:
                flags = {"calendar": ["--only", "elearning"], "login": ["--login"], "forget": ["--forget-login"], "check": [],
                         "presensi": ["--only", "presensi"], "elearning": ["--only", "elearning"]}
                env = os.environ.copy()
                env["PYTHONIOENCODING"] = "utf-8"
                if job == "calendar":
                    env.update(ELEARNING_SOURCE="calendar", SIMARI_USERNAME="", SIMARI_PASSWORD="")
                result = subprocess.run([sys.executable, str(ROOT / "check.py"), *flags[job]],
                                        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1800)
                if result.returncode:
                    message = "Sign-in failed or cancelled." if job == "login" else "Check incomplete. Review run history."
                else:
                    message = {"login": "Session saved. Run a check to refresh your data.",
                               "forget": "Session file removed. Credentials and browser profile are unchanged."}.get(job, "Check complete.")
                if job in ("check", "presensi", "elearning"):
                    history = auto.read(self.folder / "history.json", [])
                    if history and any("SIMARI" in e for e in history[0]["errors"]):
                        self.paused = True
                    elif not result.returncode and job != "elearning":
                        self.paused = False
                if job == "login" and not result.returncode:
                    self.paused = False
        except (OSError, subprocess.TimeoutExpired):
            pass
        finally:
            with self.lock:
                if self.paused and self.due:
                    cfg = load_config(ENV)
                    self.due, self.job = next_run(datetime.now(cfg.tz), auto.preferences(self.folder)), "check"
                self.busy, self.message = "", message

    def start(self, job):
        if self.busy:
            raise ValueError("Wait for the current action to finish.")
        if job in ("forget", "login"):
            (self.folder / "confirmed.json").unlink(missing_ok=True)
        self.busy, self.message = job, ""
        threading.Thread(target=self.run, args=(job,), daemon=True).start()

    def tick(self):
        with self.lock:
            if self.next_confirmation_check and not self.busy:
                now = datetime.now(self.next_confirmation_check.tzinfo)
                if not checkin.confirmed(self.folder, now):
                    self.next_confirmation_check = None
                elif not self.paused and now >= self.next_confirmation_check:
                    prefs = settings(load_config(ENV), self.folder)
                    if not prefs["schedule"] or any(a <= now.hour*60+now.minute < b for a,b in slots(now,prefs)):
                        if not self.due or now < self.due:
                            self.start("presensi")
                    self.next_confirmation_check = now + timedelta(minutes=1)
            if not self.due:
                return
            now = datetime.now(self.due.tzinfo)
            if now >= self.due:
                cfg = load_config(ENV)
                prefs = settings(cfg, self.folder)
                job = self.job
                self.due, self.job = next_job(now, prefs)
                if self.paused:
                    self.due, self.job = next_run(now, prefs), "check"
                allowed = any(start <= now.hour * 60 + now.minute < stop
                              for start, stop in slots(now, prefs))
                if not self.busy and allowed:
                    if not self.paused:
                        self.start(job)
                    elif job == "check" and cfg.check_elearning and cfg.ical_url:
                        self.start("calendar")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, value, status=200, mime="application/json"):
        body = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime if mime.startswith("image/") else mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/favicon.ico" and self.headers.get("Host") == self.server.host:
            return self.reply(b"", 204, "image/x-icon")
        files = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
                 "/style.css": ("style.css", "text/css")}
        for tab in ("ringkasan", "aktivitas", "presensi", "riwayat", "pengaturan"):
            name = f"local-art/{tab}.jpg"
            if (SITE / name).is_file():
                files["/" + name] = (name, "image/jpeg")
        if self.path not in files or self.headers.get("Host") != self.server.host:
            return self.reply({}, 404)
        name, mime = files[self.path]
        self.reply((SITE / name).read_bytes(), mime=mime)

    def do_POST(self):
        if (self.path != "/api" or self.headers.get("Host") != self.server.host
                or self.headers.get("Origin") != "http://" + self.server.host
                or not secrets.compare_digest(self.headers.get("X-Local-Key", ""), self.server.key)):
            return self.reply({}, 403)
        app = self.server.app
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size < 24000:
                return self.reply({}, 400)
            data = json.loads(self.rfile.read(size))
            action = data["action"]
            with app.lock:
                if action in ("report", "demo"):
                    return self.reply(app.report(action == "demo"))
                if action == "save" and not app.busy:
                    save_settings(data["options"], app.folder)
                    cfg = load_config(ENV)
                    app.due, app.job = next_job(datetime.now(cfg.tz), settings(cfg, app.folder))
                    if any(k in data["options"] for k in ("SIMARI_USERNAME", "SIMARI_PASSWORD")):
                        app.paused = False
                    app.message = "Settings saved."
                elif action == "clearSchedule" and not app.busy:
                    # Only reset the recurring schedule. Keep alerts and account settings intact.
                    prefs = auto.preferences(app.folder)
                    for field in ("schedule", "interval", "presensi_interval", "start", "stop",
                                  "windows", "days", "weekdays"):
                        prefs[field] = auto.DEFAULTS[field]
                    prefs["restrict_hours"] = False
                    auto.write(app.folder / "automation.json", prefs)
                    app.due, app.job = None, "check"
                    app.message = "Jadwal dihapus. Pemeriksaan manual tetap tersedia."
                elif action == "confirmMeeting" and not app.busy:
                    key = data["options"]["key"]
                    records, _ = app.store.load("presensi")
                    if key not in records or not load_config(ENV).check_presensi:
                        raise ValueError("Refresh presensi first.")
                    checkin.permit(app.folder, key, records[key], datetime.now(load_config(ENV).tz))
                    now = datetime.now(load_config(ENV).tz)
                    opening = datetime.fromisoformat(records[key]["opens"])
                    app.next_confirmation_check = opening if opening > now else now + timedelta(minutes=1)
                    app.start("presensi")
                elif action == "cancelMeeting" and not app.busy:
                    (app.folder / "confirmed.json").unlink(missing_ok=True)
                    app.message = "Check-in cancelled."
                elif action in ("check", "elearning", "presensi", "login", "forget", "test"):
                    app.start(action)
                else:
                    raise ValueError("Action unavailable while busy.")
            self.reply({"ok": True})
        except (KeyError, TypeError, ValueError, OSError) as exc:
            msg = str(exc) if type(exc) is ValueError else "Could not complete that action."
            self.reply({"error": msg}, 400)


def instance_lock(folder):
    """Hold an OS lock for the server lifetime, automatically released on exit."""
    f = open(folder / "dashboard.lock", "a+b")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        raise SystemExit("Dashboard already running. Use the link in the original terminal.")
    return f


def serve():
    os.chdir(ROOT)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.host = "127.0.0.1:" + str(server.server_port)
    server.key = secrets.token_urlsafe(32)
    server.app = App()
    server.lockfile = instance_lock(server.app.folder)
    server.timeout = 1
    url = "http://" + server.host + "/#" + server.key
    print("ULM checker · Keep this window running for scheduled checks. Ctrl+C to stop.")
    print("Private dashboard link:", url, flush=True)
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    try:
        while True:
            server.handle_request()
            server.app.tick()
    except KeyboardInterrupt:
        server.server_close()
        server.lockfile.close()


if __name__ == "__main__":
    serve()
