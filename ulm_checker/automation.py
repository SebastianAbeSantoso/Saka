"""Local preferences and opt-in actions, shared by CLI and dashboard."""
from __future__ import annotations

import json
import os
import re
import webbrowser
from pathlib import Path

import requests

from .config import load_dotenv

DEFAULTS = dict(schedule=False, interval=60, presensi_interval=0, start=7, stop=22, weekdays=False,
                restrict_hours=True, windows=[[420, 1320]], days=[0, 1, 2, 3, 4],
                auto_hadir=False, open_portal=False, discord=False, deadlines=True, attendance=True,
                updates=True, failures=True)
PORTAL = "https://portalakademik-mhs.ulm.ac.id/Presensi"
WEBHOOK = re.compile(r"https://discord\.com/api/webhooks/[0-9]+/[A-Za-z0-9._-]+")
SECRET = ("SIMARI_USERNAME", "SIMARI_PASSWORD", "ELEARNING_ICAL_URL", "DISCORD_WEBHOOK_URL")


def read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return default


def write(path, obj):
    temp = path.with_suffix(".writing")
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf8")
    temp.chmod(0o600)
    temp.replace(path)


def preferences(folder):
    old = read(folder / "automation.json", {})
    prefs = {**DEFAULTS, **old}
    if "windows" not in old:
        prefs["windows"] = [[prefs["start"] * 60, prefs["stop"] * 60]]
        prefs["restrict_hours"] = bool(old) and prefs["windows"] != [[0, 1440]]
    return prefs


def secrets(env):
    vals = load_dotenv(env)
    return {k: os.getenv(k, vals.get(k, "")) for k in SECRET}


def send_discord(url, message):
    if not WEBHOOK.fullmatch(url):
        return False
    try:
        response = requests.post(url, params={"wait": "true"}, timeout=12, allow_redirects=False,
                                 json={"content": message[:1900], "allowed_mentions": {"parse": []}})
        return 200 <= response.status_code < 300
    except requests.RequestException:
        return False


def dispatch(compared, cfg, now, folder, env, errors):
    """Run once after comparison. Keep Discord's reminders separate from desktop."""
    from .cli import notifications, pr_label, change_line
    from . import notify
    prefs = preferences(folder)
    if not (prefs["discord"] or prefs["open_portal"] or cfg.notify):
        return
    state = read(folder / "actions.json", {})
    opened = state.setdefault("opened", [])
    active = compared.get("presensi", (None, None, None, {}))[3]
    portal_opened = False
    for key, rec in active.items():
        if rec["window"] != "open":
            continue
        identity = key + ":" + rec["opens"]
        if identity in opened:
            continue
        if prefs["open_portal"] and rec["can_fill"]:
            if portal_opened or webbrowser.open(PORTAL):
                portal_opened = True
                opened.append(identity)
            else:
                errors.append("Could not open Portal Akademik. Open it manually.")
    state["opened"] = opened[-500:]
    for channel in ("desktop", "discord"):
        if not (cfg.notify if channel == "desktop" else prefs["discord"]):
            continue
        sent = state.setdefault(channel, {})
        if channel == "desktop":
            sent = notify.load_state(folder / "notified.json")
        messages = []
        if prefs["deadlines"]:
            courses = {k: v for k, v in compared.items() if k.startswith("elearning")}
            messages.extend(notifications(courses, cfg, now, sent))
        if prefs["attendance"]:
            for key, rec in active.items():
                marker = key + ":" + rec["opens"]
                if rec["window"] == "open" and marker not in sent:
                    until = rec["closes"][11:16] or "see portal"
                    messages.append(("Presensi open", pr_label(rec) + " · closes " + until))
                    sent[marker] = ["open"]
        if prefs["updates"]:
            for change in compared.get("elearning-courses", ([],))[0] or []:
                if change.field in ("grading", "submission", "completion", "name") or (
                        change.kind == "removed" or change.kind == "new" and
                        not (change.record.get("due") or change.record.get("closes"))):
                    messages.append(("Course update", change_line(change, cfg.tz)))
        if prefs["failures"] and errors and not sent.get("failure"):
            messages.append(("Check incomplete", "Review the local dashboard for details."))
            sent["failure"] = True
        if not errors:
            sent.pop("failure", None)
        if channel == "desktop":
            if messages:
                title, body = messages[0]
                if len(messages) > 1:
                    title += f" (+{len(messages)-1} more)"
                if not notify.send(title, body):
                    errors.append("Desktop alerts unavailable.")
            notify.save_state(sent, folder / "notified.json")
        else:
            queue = state.setdefault("pending", [])
            queue.extend(f"**{title}** · {body[:400]}" for title, body in messages)
            queue[:] = queue[-100:]
            if queue:
                batch = []
                while queue and len("\n".join(batch + [queue[0]])) < 1800:
                    batch.append(queue.pop(0))
                if not send_discord(secrets(env)["DISCORD_WEBHOOK_URL"],
                                    "**ULM checker** · " + now.strftime("%d %b %H:%M") + "\n" + "\n".join(batch)):
                    queue[:0] = batch
                    errors.append("Discord delivery failed. Check the webhook. Alerts queued for retry.")
    write(folder / "actions.json", state)
