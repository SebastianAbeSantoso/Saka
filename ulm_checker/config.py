"""Reads settings from a .env file (and the environment). No extra packages needed."""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import timedelta, timezone, tzinfo
from pathlib import Path


def load_dotenv(path: str | os.PathLike) -> dict[str, str]:
    """Parse a simple KEY=VALUE .env file. Lines starting with # are ignored.
    Values may be wrapped in single or double quotes."""
    values: dict[str, str] = {}
    p = Path(path)
    if not p.exists():
        return values
    for raw in p.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        elif " #" in value:  # inline comment after an unquoted value
            value = value.split(" #", 1)[0].rstrip()
        values[key] = value
    return values


def get_tz(name: str) -> tzinfo:
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception:  # tzdata missing (common on Windows without `pip install tzdata`)
        if name in ("Asia/Makassar", "WITA"):
            return timezone(timedelta(hours=8), "WITA")
        return timezone.utc


@dataclass
class Config:
    username: str = ""
    password: str = ""
    ical_url: str = ""
    lookahead_days: int = 14
    notify: bool = False
    notify_hours: int = 24
    tz_name: str = "Asia/Makassar"
    check_elearning: bool = True
    check_presensi: bool = True
    state_dir: str = ""
    log_dir: str = ""
    elearning_source: str = "auto"   # auto / courses / calendar
    courses_scope: str = "inprogress"  # inprogress / all
    delay: float = 0.3
    keep_logs: int = 200
    simari_base: str = "https://simari.ulm.ac.id"
    elearning_base: str = "https://elearning.ulm.ac.id"
    portal_base: str = "https://portalakademik-mhs.ulm.ac.id"

    @property
    def tz(self) -> tzinfo:
        return get_tz(self.tz_name)

    @property
    def has_login(self) -> bool:
        return bool(self.username and self.password)


def _truthy(v: str | None, default: bool) -> bool:
    if v is None or v == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "y", "on")


def load_config(env_path: str | os.PathLike = ".env") -> Config:
    file_vals = load_dotenv(env_path)

    def get(key: str, default: str = "") -> str:
        # Real environment variables win over the file, so you can override one-off.
        return os.environ.get(key, file_vals.get(key, default))

    return Config(
        username=get("SIMARI_USERNAME"),
        password=get("SIMARI_PASSWORD"),
        ical_url=get("ELEARNING_ICAL_URL"),
        lookahead_days=int(get("LOOKAHEAD_DAYS", "14") or 14),
        notify=_truthy(get("NOTIFY"), False),
        notify_hours=int(get("NOTIFY_HOURS", "24") or 24),
        tz_name=get("TIMEZONE", "Asia/Makassar") or "Asia/Makassar",
        check_elearning=_truthy(get("CHECK_ELEARNING"), True),
        check_presensi=_truthy(get("CHECK_PRESENSI"), True),
        state_dir=get("STATE_DIR"),
        log_dir=get("LOG_DIR"),
        elearning_source=(get("ELEARNING_SOURCE", "auto") or "auto").lower(),
        courses_scope=(get("COURSES", "inprogress") or "inprogress").lower(),
        delay=float(get("REQUEST_DELAY", "0.3") or 0.3),
        keep_logs=int(get("KEEP_LOGS", "200") or 200),
    )
