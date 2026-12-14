"""Saved snapshots, change detection and the run log.

state/elearning.json   every activity from the last run (one record per activity)
state/presensi.json    every presensi meeting from the last run
state/notified.json    which reminders were already shown
logs/run-YYYYmmdd-HHMMSS.log   everything one run read, then what changed
logs/changes.jsonl     every change ever found, one JSON line each
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass
class Change:
    kind: str            # new / changed / removed
    area: str            # elearning / presensi
    key: str
    label: str           # human name, e.g. "Visualisasi Data: Tugas 1"
    field: str = ""
    old: object = None
    new: object = None
    record: dict | None = None

    def line(self) -> str:
        if self.kind == "new":
            return f"NEW      {self.label}"
        if self.kind == "removed":
            return f"REMOVED  {self.label}"
        return f"CHANGED  {self.label}: {self.field} {fmt_val(self.old)} -> {fmt_val(self.new)}"


def fmt_val(v) -> str:
    if v in (None, ""):
        return "(none)"
    if isinstance(v, bool):
        return "yes" if v else "no"
    s = str(v)
    # ISO datetime -> shorter
    try:
        dt = datetime.fromisoformat(s)
        day = ("Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min")[dt.weekday()]
        return f"{day} {dt:%d %b %Y %H:%M}"
    except ValueError:
        return s


def diff(area: str, old: dict[str, dict], new: dict[str, dict], fields: list[str], label_of) -> list[Change]:
    changes: list[Change] = []
    for key, rec in new.items():
        if key not in old:
            changes.append(Change("new", area, key, label_of(rec), record=rec))
            continue
        for f in fields:
            if old[key].get(f) != rec.get(f):
                changes.append(Change("changed", area, key, label_of(rec), f, old[key].get(f), rec.get(f), rec))
    for key, rec in old.items():
        if key not in new:
            changes.append(Change("removed", area, key, label_of(rec), record=rec))
    return changes


class Store:
    def __init__(self, state_dir: Path, log_dir: Path, keep_logs: int = 200):
        self.state_dir = Path(state_dir)
        self.log_dir = Path(log_dir)
        self.keep_logs = keep_logs
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)

    # snapshots
    def load(self, name: str) -> tuple[dict, str | None]:
        p = self.state_dir / f"{name}.json"
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return data.get("items", {}), data.get("saved_at")
        except FileNotFoundError:
            return {}, None
        except Exception:
            # A broken file is kept aside, and this run starts fresh.
            p.replace(p.with_suffix(".broken.json"))
            return {}, None

    def save(self, name: str, items: dict, saved_at: datetime) -> None:
        p = self.state_dir / f"{name}.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"saved_at": saved_at.isoformat(), "items": items}, indent=1,
                                  ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)

    # logs
    def new_run_log(self, now: datetime) -> "RunLog":
        self._rotate()
        return RunLog(self.log_dir / f"run-{now:%Y%m%d-%H%M%S}.log", now.tzinfo)

    def append_changes(self, changes: list[Change], now: datetime) -> None:
        if not changes:
            return
        with open(self.log_dir / "changes.jsonl", "a", encoding="utf-8") as fh:
            for c in changes:
                fh.write(json.dumps({"at": now.isoformat(), "kind": c.kind, "area": c.area, "key": c.key,
                                     "label": c.label, "field": c.field, "old": c.old, "new": c.new},
                                    ensure_ascii=False, default=str) + "\n")

    def _rotate(self) -> None:
        logs = sorted(self.log_dir.glob("run-*.log"))
        for old in logs[: max(0, len(logs) - self.keep_logs + 1)]:
            try:
                old.unlink()
            except OSError:
                pass


class RunLog:
    """Everything a run reads goes in here, line by line, with the time."""

    def __init__(self, path: Path | None, tz=None):
        self.path = path
        self.tz = tz
        self._fh = open(path, "a", encoding="utf-8") if path else None

    def __call__(self, msg: str) -> None:
        if self._fh:
            self._fh.write(f"{datetime.now(self.tz):%H:%M:%S} {msg}\n")
            self._fh.flush()

    def close(self) -> None:
        if self._fh:
            self._fh.close()
            self._fh = None
