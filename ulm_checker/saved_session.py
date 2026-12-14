"""Keeps the sign-in you made in the browser window (python check.py --login),
so later runs can read e-learning and Portal Akademik without logging in again.

The file holds session cookies for *.ulm.ac.id only. Anyone who has it can use
your SIMARI session until it expires, so it stays in state/ on your computer."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

DOMAIN = "ulm.ac.id"


def _ours(domain: str) -> bool:
    d = (domain or "").lstrip(".").lower()
    return d == DOMAIN or d.endswith("." + DOMAIN)


def save_browser_cookies(path: Path, cookies: list[dict], user_agent: str) -> int:
    """cookies: Playwright's context.cookies() list. Returns how many were kept."""
    kept = [{"name": c["name"], "value": c["value"], "domain": c.get("domain", ""),
             "path": c.get("path", "/"), "expires": c.get("expires", -1), "secure": bool(c.get("secure"))}
            for c in cookies if _ours(c.get("domain", ""))]
    _write(path, {"saved_at": datetime.now(timezone.utc).isoformat(), "user_agent": user_agent, "cookies": kept})
    return len(kept)


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)


def load_into(sess, path: Path) -> dict | None:
    """Put the saved cookies into a SafeSession. Returns the file's info, or None."""
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    now = datetime.now(timezone.utc).timestamp()
    jar = sess.s.cookies
    n = 0
    for c in data.get("cookies", []):
        exp = c.get("expires", -1)
        if exp not in (None, -1) and exp > 0 and exp < now:
            continue  # already expired
        if not _ours(c.get("domain", "")):
            continue
        jar.set(c["name"], c["value"], domain=c.get("domain", ""), path=c.get("path", "/"),
                secure=c.get("secure", False), expires=None if exp in (None, -1) else int(exp))
        n += 1
    if data.get("user_agent"):
        # Use the same browser identity the sign-in was made with.
        sess.s.headers["User-Agent"] = data["user_agent"]
    data["loaded"] = n
    return data


def save_back(sess, path: Path, info: dict) -> None:
    """After a run, keep any cookies the sites refreshed, so the sign-in lasts longer."""
    cookies = []
    for c in sess.s.cookies:
        if not _ours(c.domain):
            continue
        cookies.append({"name": c.name, "value": c.value, "domain": c.domain, "path": c.path,
                        "expires": c.expires if c.expires else -1, "secure": bool(c.secure)})
    if cookies:
        _write(path, {"saved_at": info.get("saved_at"), "refreshed_at": datetime.now(timezone.utc).isoformat(),
                      "user_agent": info.get("user_agent", ""), "cookies": cookies})
