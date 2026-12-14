from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Deadline:
    course: str
    title: str
    due: datetime            # timezone-aware
    url: str = ""
    source: str = "e-learning"
    done: bool | None = None  # None when the source doesn't say
    uid: str = ""

    @property
    def key(self) -> str:
        return f"deadline:{self.uid or self.title}:{int(self.due.timestamp())}"


@dataclass
class PresensiItem:
    course: str
    meeting: str             # "Pertemuan 15"
    opens: datetime | None
    closes: datetime | None
    status: str              # Hadir / Sakit / Izin / Tanpa Keterangan / ""
    can_fill: bool           # the portal's own isbisaabsen flag
    self_service: bool       # "Presensi Mandiri"
    topic: str = ""
    class_id: str = ""
    meeting_id: str = ""
    raw: dict = field(default_factory=dict, repr=False)

    @property
    def key(self) -> str:
        if self.class_id and self.meeting_id:
            return f"presensi:{self.class_id}:{self.meeting_id}"
        stamp = int(self.opens.timestamp()) if self.opens else 0
        return f"presensi:{self.course}:{self.meeting}:{stamp}"

    def as_record(self, now: datetime) -> dict:
        return {
            "course": self.course, "class_id": self.class_id, "meeting": self.meeting, "topic": self.topic,
            "opens": self.opens.isoformat() if self.opens else "",
            "closes": self.closes.isoformat() if self.closes else "",
            "status": self.status, "can_fill": self.can_fill, "self_service": self.self_service,
            "window": self.state(now),
        }

    @classmethod
    def from_record(cls, r: dict) -> "PresensiItem":
        return cls(course=r.get("course", ""), meeting=r.get("meeting", ""),
                   opens=datetime.fromisoformat(r["opens"]) if r.get("opens") else None,
                   closes=datetime.fromisoformat(r["closes"]) if r.get("closes") else None,
                   status=r.get("status", ""), can_fill=bool(r.get("can_fill")),
                   self_service=bool(r.get("self_service")), topic=r.get("topic", ""),
                   class_id=r.get("class_id", ""))

    def state(self, now: datetime) -> str:
        """open    : window is running now and you aren't marked present yet
        upcoming   : window opens later
        missed     : window is over and you're still 'Tanpa Keterangan'
        done       : already Hadir / Sakit / Izin
        unknown    : no window given"""
        st = self.status.strip().lower()
        if st in ("hadir", "sakit", "izin", "ijin", "dispensasi"):
            return "done"
        if self.can_fill:
            return "open"
        if self.opens and self.closes:
            if self.opens <= now <= self.closes:
                return "open"
            if now < self.opens:
                return "upcoming"
            return "missed"
        return "unknown"
