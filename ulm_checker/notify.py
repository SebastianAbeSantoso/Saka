"""Optional desktop notifications, and a small state file so a scheduled run
doesn't repeat the same reminder every hour."""
from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

STATE_FILE = Path.home() / ".ulm-checker-state.json"  # only a default; check.py uses state/notified.json


def load_state(path: Path = STATE_FILE) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(state: dict, path: Path = STATE_FILE) -> None:
    try:
        path.write_text(json.dumps(state, indent=1), encoding="utf-8")
    except OSError:
        pass


def already_sent(state: dict, key: str, stage: str) -> bool:
    return stage in state.get(key, [])


def mark_sent(state: dict, key: str, stage: str) -> None:
    state.setdefault(key, [])
    if stage not in state[key]:
        state[key].append(stage)


def send(title: str, message: str) -> bool:
    """Show a desktop notification. Returns False when no method worked;
    the summary is still printed either way."""
    try:
        from plyer import notification  # type: ignore

        notification.notify(title=title, message=message[:250], app_name="ULM checker", timeout=10)
        return True
    except Exception:
        pass
    system = platform.system()
    try:
        if system == "Windows":
            ps = (
                "Add-Type -AssemblyName System.Windows.Forms;"
                "$n=New-Object System.Windows.Forms.NotifyIcon;"
                "$n.Icon=[System.Drawing.SystemIcons]::Information;$n.Visible=$true;"
                "$n.ShowBalloonTip(10000,$env:ULMT,$env:ULMM,'Info');Start-Sleep -s 11;$n.Dispose()"
            )
            env = {**__import__("os").environ, "ULMT": title, "ULMM": message[:250]}
            subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps], env=env)
            return True
        if system == "Darwin":
            script = 'display notification (system attribute "ULMM") with title (system attribute "ULMT")'
            env = {**__import__("os").environ, "ULMT": title, "ULMM": message[:250]}
            subprocess.run(["osascript", "-e", script], env=env, check=False)
            return True
        if shutil.which("notify-send"):
            subprocess.run(["notify-send", title, message[:250]], check=False)
            return True
    except Exception:
        pass
    return False
