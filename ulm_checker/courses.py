"""Per-course scan of ULM e-learning (Moodle).

For every course you're enrolled in, this:
  1. opens the course page and reads all of it (every section; if the course
     shows one section per page, it opens each section page too),
  2. lists every activity it finds,
  3. opens the page of each activity that can have dates (assignments, quizzes,
     forums, ...) and reads its Opened / Due / Closes dates and, for
     assignments, your submission status.

Everything is a plain GET. Nothing is clicked, ticked or submitted.
"""
from __future__ import annotations

import re
import time as _time
from dataclasses import asdict, dataclass, field
from datetime import datetime, tzinfo
from urllib.parse import parse_qs, urlparse

from .elearning import extract_sesskey, saml_start_url
from .sso import SafeSession, sso_login


def _parse_html(html):
    try:
        from bs4 import BeautifulSoup
    except ModuleNotFoundError as exc:
        if exc.name != "bs4":
            raise
        from .moodle_html import parse
        return parse(html)
    return BeautifulSoup(html, "html.parser")


# Activity types whose own page can show dates worth tracking.
DATED_MODS = {"assign", "quiz", "forum", "lesson", "workshop", "choice", "feedback", "data",
              "scorm", "h5pactivity", "lti", "attendance"}

MONTHS = {
    # English
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7,
    "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    # Bahasa Indonesia
    "januari": 1, "februari": 2, "maret": 3, "mei": 5, "juni": 6, "juli": 7, "agustus": 8,
    "oktober": 10, "desember": 12,
}

# Label on the page -> our field name
DATE_LABELS = {
    "opened": "opens", "opens": "opens", "open": "opens", "dibuka": "opens", "buka": "opens",
    "due": "due", "tenggat": "due", "batas waktu": "due", "jatuh tempo": "due",
    "closes": "closes", "closed": "closes", "close": "closes", "ditutup": "closes", "tutup": "closes",
    "cut-off date": "cutoff", "batas akhir": "cutoff",
}

_DATE_RE = re.compile(
    r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})(?:,?\s*(?:pukul\s*)?(\d{1,2})[:.](\d{2})\s*([AaPp][Mm])?)?")


def parse_moodle_date(text: str, tz: tzinfo) -> datetime | None:
    """'Thursday, 27 August 2026, 12:00 PM' or 'Kamis, 27 Agustus 2026, 12:00'"""
    m = _DATE_RE.search(text or "")
    if not m:
        return None
    day, mon, year, hh, mm, ampm = m.groups()
    month = MONTHS.get(mon.lower())
    if not month:
        return None
    hour, minute = (int(hh), int(mm)) if hh else (23, 59)
    if ampm:
        ampm = ampm.lower()
        if ampm == "pm" and hour != 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
    try:
        return datetime(int(year), month, int(day), hour, minute, tzinfo=tz)
    except ValueError:
        return None


@dataclass
class Activity:
    cmid: str
    course_id: str
    course: str
    section: str
    modtype: str
    name: str
    url: str
    completion: str = ""          # done / not done / "" when the course doesn't track it
    opens: str = ""               # ISO datetimes, "" when not shown
    due: str = ""
    closes: str = ""
    cutoff: str = ""
    submission: str = ""          # assignments: "Submitted for grading", "No attempt", ...
    grading: str = ""
    time_remaining: str = ""
    page_read: bool = False

    @property
    def key(self) -> str:
        return f"cm:{self.cmid}"

    @property
    def deadline(self) -> str:
        return self.due or self.closes or self.cutoff

    def as_record(self) -> dict:
        d = asdict(self)
        d.pop("time_remaining")  # changes every run, so it isn't compared
        return d


@dataclass
class Course:
    id: str
    name: str
    url: str
    sections_read: int = 0
    activities: list[Activity] = field(default_factory=list)
    failed: str = ""   # why the course page couldn't be read, if it couldn't


# ---------------------------------------------------------------- course list

def parse_course_list_ajax(payload) -> list[Course]:
    if isinstance(payload, list):
        payload = payload[0]
    if payload.get("error"):
        raise RuntimeError("e-learning refused the course list: " + str((payload.get("exception") or {}).get("message")))
    out = []
    for c in payload["data"].get("courses", []):
        out.append(Course(id=str(c["id"]), name=c.get("fullname") or c.get("shortname") or str(c["id"]),
                          url=c.get("viewurl") or ""))
    return out


def parse_course_list_select(html: str) -> list[Course]:
    """Fallback: the course picker on the calendar page."""
    soup = _parse_html(html)
    sel = soup.find("select", attrs={"name": "course"})
    out = []
    for opt in sel.find_all("option") if sel else []:
        val = (opt.get("value") or "").strip()
        if val.isdigit() and val != "1":  # 1 is the site itself ("All courses")
            out.append(Course(id=val, name=opt.get_text(" ", strip=True), url=""))
    return out


def list_courses(sess: SafeSession, base: str, sesskey: str | None, classification: str = "inprogress",
                 log=print) -> list[Course]:
    if sesskey:
        body = [{"index": 0, "methodname": "core_course_get_enrolled_courses_by_timeline_classification",
                 "args": {"offset": 0, "limit": 0, "classification": classification, "sort": "fullname"}}]
        url = f"{base}/lib/ajax/service.php?sesskey={sesskey}&info=core_course_get_enrolled_courses_by_timeline_classification"
        try:
            courses = parse_course_list_ajax(sess.post_ajax_readonly(url, body).json())
            if courses:
                log(f"course list: {len(courses)} courses ({classification}) from the dashboard list")
                return courses
        except Exception as e:  # fall back below
            log(f"course list: dashboard list failed ({e}); trying the calendar page")
    courses = parse_course_list_select(sess.get(f"{base}/calendar/view.php?view=upcoming").text)
    log(f"course list: {len(courses)} courses from the calendar page")
    return courses


# ---------------------------------------------------------------- course page

def _clean_name(el) -> str:
    el = _parse_html(str(el))
    for hidden in el.select(".accesshide, .sr-only, .visually-hidden"):
        hidden.decompose()
    return el.get_text(" ", strip=True)


def _completion(li) -> str:
    box = li.select_one('[data-region="completion-info"], .activity-completion, .completion-info')
    if box is None:
        return ""
    html = str(box)
    if "manual:undo" in html or re.search(r"completion-y|badge-success|alert-success|bg-success|btn-outline-success", html):
        return "done"
    if "manual:mark" in html or re.search(r"completion-n|todo|badge-secondary|alert-secondary", html, re.I):
        return "not done"
    text = box.get_text(" ", strip=True).lower()
    if text.startswith("done") or "selesai" in text:
        return "done"
    return "not done" if text else ""


def parse_course_page(html: str, course: Course, base: str) -> tuple[list[Activity], list[str]]:
    """Returns (activities on this page, links to other section pages)."""
    soup = _parse_html(html)
    acts = []
    for li in soup.select("li.activity"):
        m = re.match(r"module-(\d+)", li.get("id", ""))
        if not m:
            continue
        cmid = m.group(1)
        mod = re.search(r"modtype_(\w+)", " ".join(li.get("class", [])))
        modtype = mod.group(1) if mod else ""
        link = li.select_one("a.aalink") or li.select_one("a[href*='/mod/']")
        name_el = li.select_one(".instancename") or link
        name = _clean_name(name_el) if name_el is not None else (li.get("data-activityname") or "")
        if not name:
            info = li.select_one("[data-activityname]")
            name = info.get("data-activityname", "") if info else ""
        sec_el = li.find_parent(lambda t: t.name in ("li", "div", "section") and (
            "section" in t.get("class", []) or "course-section" in t.get("class", [])))
        section = ""
        if sec_el is not None:
            sname = sec_el.select_one(".sectionname, h3, [data-for='section_title']")
            section = sname.get_text(" ", strip=True) if sname else (sec_el.get("aria-label") or "")
        acts.append(Activity(
            cmid=cmid, course_id=course.id, course=course.name, section=section, modtype=modtype,
            name=name, url=(link.get("href") if link is not None else "") or f"{base}/mod/{modtype}/view.php?id={cmid}",
            completion=_completion(li),
        ))
    sec_links: set[str] = set()
    # Only courses that show one section per page need their section pages opened.
    if not soup.select(".section-summary, .single-section, .section_summary"):
        return acts, []
    for a in soup.select("a[href*='/course/view.php']"):
        q = parse_qs(urlparse(a.get("href", "")).query)
        if q.get("id", [""])[0] == course.id and "section" in q:
            sec_links.add(f"{base}/course/view.php?id={course.id}&section={q['section'][0]}")
    return acts, sorted(sec_links)


# ---------------------------------------------------------------- activity page

def parse_activity_page(html: str, act: Activity, tz: tzinfo) -> Activity:
    soup = _parse_html(html)
    region = soup.select_one('[data-region="activity-dates"], .activity-dates')
    lines: list[str] = []
    if region is not None:
        lines = [d.get_text(" ", strip=True) for d in region.find_all("div") if not d.find("div")]
        if not lines:
            lines = [region.get_text(" ", strip=True)]
    else:
        # Older themes: dates in the intro box or a plain table
        for el in soup.select(".box.quizinfo p, .generaltable tr, #intro p, .activity-header div"):
            lines.append(el.get_text(" ", strip=True))
    for line in lines:
        label, sep, rest = line.partition(":")
        key = DATE_LABELS.get(label.strip().lower())
        if key and sep:
            dt = parse_moodle_date(rest, tz)
            if dt:
                setattr(act, key, dt.isoformat())

    table = soup.select_one(".submissionstatustable")
    if table is not None:
        for tr in table.find_all("tr"):
            th, td = tr.find("th"), tr.find("td")
            if not th or not td:
                continue
            label = th.get_text(" ", strip=True).lower()
            value = td.get_text(" ", strip=True)
            if label in ("submission status", "status pengiriman", "status pengumpulan"):
                act.submission = value
            elif label in ("grading status", "status penilaian"):
                act.grading = value
            elif label in ("time remaining", "sisa waktu"):
                act.time_remaining = value
            elif label in ("due date", "batas waktu") and not act.due:
                dt = parse_moodle_date(value, tz)
                if dt:
                    act.due = dt.isoformat()
    act.page_read = True
    return act


# ---------------------------------------------------------------- whole scan

def scan_all(sess: SafeSession, base: str, username: str, password: str, tz: tzinfo, log=print,
             save_login_page: str | None = None, classification: str = "inprogress",
             delay: float = 0.3) -> list[Course]:
    sso_login(sess, saml_start_url(sess, base), username, password, save_login_page)
    sesskey = extract_sesskey(sess.get(f"{base}/my/").text)
    log("signed in to e-learning" + ("" if sesskey else " (no session key found on the dashboard)"))
    courses = list_courses(sess, base, sesskey, classification, log)
    if not courses:
        raise RuntimeError("found no courses, so the sign-in probably didn't carry over to e-learning")
    for c in courses:
        try:
            _scan_course(sess, base, c, tz, log, delay)
        except Exception as e:  # one broken course doesn't stop the others
            c.failed = f"{type(e).__name__}: {e}"
            log(f"[{c.name}] could not read the course: {c.failed}")
    return courses


def _scan_course(sess: SafeSession, base: str, c: Course, tz: tzinfo, log, delay: float) -> None:
    url = f"{base}/course/view.php?id={c.id}"
    _time.sleep(delay)
    log(f"[{c.name}] reading {url}")
    resp = sess.get(url)
    resp.raise_for_status()
    acts, sec_links = parse_course_page(resp.text, c, base)
    c.sections_read = 1
    seen = {a.cmid for a in acts}
    for sl in sec_links:  # courses that show one section per page
        _time.sleep(delay)
        log(f"[{c.name}] reading {sl}")
        more, _ = parse_course_page(sess.get(sl).text, c, base)
        c.sections_read += 1
        for a in more:
            if a.cmid not in seen:
                acts.append(a)
                seen.add(a.cmid)
    log(f"[{c.name}] {len(acts)} activities in {c.sections_read} page(s)")
    for a in acts:
        if a.modtype in DATED_MODS:
            _time.sleep(delay)
            try:
                r = sess.get(a.url)
                r.raise_for_status()
                parse_activity_page(r.text, a, tz)
            except Exception as e:
                log(f"[{c.name}]   could not read {a.name!r}: {e}")
        log(f"[{c.name}]   {a.modtype:<10} {a.name!r} section={a.section!r} completion={a.completion or '-'}"
            f" opens={a.opens or '-'} due={a.due or '-'} closes={a.closes or '-'}"
            f" submission={a.submission or '-'} grading={a.grading or '-'}")
    c.activities = acts
