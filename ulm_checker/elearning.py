"""Helpers for ULM e-learning (Moodle at elearning.ulm.ac.id): the calendar
link (ELEARNING_ICAL_URL) and the bits the per-course scan in courses.py needs.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, time, timedelta, timezone, tzinfo
from urllib.parse import urlencode

from .models import Deadline
from .sso import SafeSession

# ---------------------------------------------------------------- calendar link


def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw.startswith((" ", "\t")) and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def _ics_unescape(v: str) -> str:
    return (v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",")
             .replace("\\;", ";").replace("\\\\", "\\"))


def _parse_ics_dt(value: str, params: dict[str, str], tz: tzinfo) -> datetime | None:
    value = value.strip()
    try:
        if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
            d = datetime.strptime(value[:8], "%Y%m%d").date()
            return datetime.combine(d, time(23, 59), tz)
        if value.endswith("Z"):
            return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        naive = datetime.strptime(value, "%Y%m%dT%H%M%S")
        tzid = params.get("TZID")
        if tzid:
            from .config import get_tz
            return naive.replace(tzinfo=get_tz(tzid))
        return naive.replace(tzinfo=tz)
    except ValueError:
        return None


def parse_ics(text: str, tz: tzinfo) -> list[Deadline]:
    out: list[Deadline] = []
    cur: dict | None = None
    for line in _unfold(text):
        if line == "BEGIN:VEVENT":
            cur = {}
            continue
        if line == "END:VEVENT":
            if cur is not None and cur.get("start"):
                out.append(Deadline(
                    course=cur.get("CATEGORIES", ""),
                    title=cur.get("SUMMARY", "(no title)"),
                    due=cur["start"],
                    url=cur.get("URL", ""),
                    uid=cur.get("UID", ""),
                ))
            cur = None
            continue
        if cur is None or ":" not in line:
            continue
        head, _, value = line.partition(":")
        name, *param_parts = head.split(";")
        params = dict(p.split("=", 1) for p in param_parts if "=" in p)
        name = name.upper()
        if name == "DTSTART":
            cur["start"] = _parse_ics_dt(value, params, tz)
        elif name in ("SUMMARY", "CATEGORIES", "URL", "UID", "DESCRIPTION"):
            cur[name] = _ics_unescape(value)
    return out


def fetch_ics(url: str, sess: SafeSession, tz: tzinfo) -> list[Deadline]:
    resp = sess.get(url)
    resp.raise_for_status()
    if "BEGIN:VCALENDAR" not in resp.text:
        raise RuntimeError("ELEARNING_ICAL_URL didn't return a calendar. Make a new one in e-learning "
                           "(Calendar > Export calendar > Get calendar URL).")
    return parse_ics(resp.text, tz)


# ---------------------------------------------------------------- Moodle session

PUBLIC_CONFIG_PATH = "/lib/ajax/service-nologin.php"


def saml_start_url(sess: SafeSession, base: str) -> str:
    """Ask Moodle (no login needed) which SAML link its login page uses."""
    body = json.dumps([{"index": 0, "methodname": "tool_mobile_get_public_config", "args": {}}])
    url = f"{base}{PUBLIC_CONFIG_PATH}?{urlencode({'info': 'tool_mobile_get_public_config', 'args': body})}"
    try:
        data = sess.get(url).json()
        for idp in data[0]["data"].get("identityproviders", []):
            if "saml2" in idp.get("url", ""):
                return idp["url"]
    except Exception:
        pass
    return f"{base}/auth/saml2/login.php?wants&passive=off"


def extract_sesskey(html: str) -> str | None:
    m = re.search(r'"sesskey"\s*:\s*"([A-Za-z0-9]+)"', html)
    return m.group(1) if m else None


def within(items: list[Deadline], now: datetime, days: int, grace_hours: int = 24) -> list[Deadline]:
    lo = now - timedelta(hours=grace_hours)
    hi = now + timedelta(days=days)
    return sorted((d for d in items if lo <= d.due <= hi), key=lambda d: d.due)
