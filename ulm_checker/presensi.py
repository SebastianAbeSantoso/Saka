"""Presensi (class attendance) from Portal Akademik Mahasiswa.

Portal Akademik's "Presensi Kuliah" page loads two JSON lists:
  GET /Presensi/krsGrid                 your classes this semester (id_kelas)
  GET /Presensi/presensiGrid/{id_kelas} the meetings of one class, with the
                                        self-attendance window and your status
This module only reads those. Filling in presensi is a separate POST on the
portal, and this tool never sends it (SafeSession blocks it too).
"""
from __future__ import annotations

from datetime import datetime, tzinfo

from .models import PresensiItem
from .sso import SafeSession, sso_login


def _dt(value: str | None, tz: tzinfo) -> datetime | None:
    if not value:
        return None
    value = value.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=tz)
        except ValueError:
            continue
    return None


def nice_name(name: str) -> str:
    """MANAJEMEN PROYEK TI -> Manajemen Proyek TI, LAYANAN DAN SISTEM -> Layanan dan Sistem"""
    words = []
    for i, w in enumerate((name or "").split()):
        if len(w) <= 2 and w.isalpha():
            words.append(w.upper())
        elif i and w.lower() in ("dan", "di", "ke", "untuk", "dengan", "of", "and"):
            words.append(w.lower())
        else:
            words.append(w.capitalize())
    return " ".join(words)


def _check(payload: dict, what: str) -> list:
    if not isinstance(payload, dict) or "data" not in payload:
        raise RuntimeError(f"Portal Akademik sent something unexpected for {what}.")
    code = payload.get("code")
    if code not in (None, 200, "200"):
        raise RuntimeError(f"Portal Akademik said {code} for {what}: {payload.get('message', '')}")
    return payload.get("data") or []


def parse_classes(payload: dict) -> list[dict]:
    return [
        {"id_kelas": str(c.get("id_kelas")), "course": nice_name(c.get("mk") or ""),
         "code": c.get("kode_mk", ""), "schedule": ", ".join(c.get("jadwal") or [])}
        for c in _check(payload, "your class list")
        if c.get("id_kelas")
    ]


def parse_meetings(payload: dict, course: str, tz: tzinfo, class_id: str = "") -> list[PresensiItem]:
    out = []
    for r in _check(payload, course):
        out.append(PresensiItem(
            course=course,
            meeting=f"Pertemuan {r.get('no_pertemuan', '?')}",
            opens=_dt(r.get("tgl_mulai_presensi_plain"), tz),
            closes=_dt(r.get("tgl_selesai_presensi_plain"), tz),
            status=(r.get("keterangan") or "").strip(),
            can_fill=str(r.get("isbisaabsen") or "0") == "1",
            self_service=str(r.get("ismandiri") or "0") == "1",
            topic=(r.get("pokok_bahasan") or "").strip(),
            class_id=class_id,
            meeting_id=str(r.get("kode_pertemuan") or ""),
            raw=r,
        ))
    return out


def _json(resp, what: str):
    try:
        return resp.json()
    except ValueError:
        raise RuntimeError(f"Portal Akademik sent a web page instead of {what}. The sign-in may not have "
                           "carried over; try again, or run with --save-login-page login-page.html.")


def fetch_presensi(sess: SafeSession, base: str, username: str, password: str, tz: tzinfo,
                   save_login_page: str | None = None, log=print, delay: float = 0.3) -> list[PresensiItem]:
    import time as _time
    from datetime import datetime as _dt

    sso_login(sess, f"{base}/saml/initLogin", username, password, save_login_page)
    log("signed in to Portal Akademik")
    hdrs = {"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"}
    resp = sess.get(f"{base}/Presensi/krsGrid", headers=hdrs)
    resp.raise_for_status()
    classes = parse_classes(_json(resp, "your class list"))
    log(f"presensi: {len(classes)} classes this semester")
    items: list[PresensiItem] = []
    now = _dt.now(tz)
    for c in classes:
        _time.sleep(delay)
        log(f"[{c['course']}] reading presensi list (class {c['id_kelas']}, {c['schedule']})")
        r = sess.get(f"{base}/Presensi/presensiGrid/{c['id_kelas']}", headers=hdrs)
        r.raise_for_status()
        meetings = parse_meetings(_json(r, c["course"]), c["course"], tz, c["id_kelas"])
        log(f"[{c['course']}] {len(meetings)} meetings")
        for m in meetings:
            log(f"[{c['course']}]   {m.meeting:<13} status={m.status or '-'} window="
                f"{m.opens.isoformat() if m.opens else '-'} .. {m.closes.isoformat() if m.closes else '-'}"
                f" can_fill={'yes' if m.can_fill else 'no'} -> {m.state(now)}")
        items.extend(meetings)
    return items
