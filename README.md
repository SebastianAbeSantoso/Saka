# ULM Checker

Track ULM Moodle deadlines, course changes and Portal Akademik attendance from the command line.

Try two offline sample checks with `python check.py --demo` after installing the dependencies.

## Setup (once)

Needs Python 3.10 or newer, and Chrome or Edge for the sign-in window.

```bash
cd ULM-simari-checker
python -m pip install -r requirements.txt
python check.py --login
python check.py
```

If you have neither Chrome nor Edge, also run `python -m playwright install chromium`.

Other optional settings in `.env`:

- `ELEARNING_ICAL_URL` (recommended backup): in e-learning open **Calendar > Export calendar**, pick **All courses** and **Recent and next 60 days**, press **Get calendar URL**, and paste the link.

`.env` holds your password in plain text, so keep it to yourself: don't commit it and don't share the folder with it inside. The calendar link is private too; you can reset it on the same export page.

## Run

```bash
python check.py --login         # sign in (first time, and when the sign-in expires)
python check.py                 # both checks, prints only what changed
python check.py --all           # also list everything coming up
python check.py --notify        # plus desktop notifications
python check.py --only presensi # or --only elearning
python check.py --json          # changes and current items as JSON
python check.py --demo          # two sample runs, no login, no network
```

The exit code is 0 when everything worked and 1 when a check failed (the reason is printed after a `!`).

With `--notify` (or `NOTIFY=1`) you get a notification when a presensi window opens, when a new deadline appears or one moves, and when a deadline is within `NOTIFY_HOURS` and again within 3 hours. Notifications use `plyer` if you install it, otherwise PowerShell on Windows, `osascript` on macOS and `notify-send` on Linux.

## Optional external scheduling


**Windows (Task Scheduler)**, hourly from 07:00:

```bat
schtasks /Create /SC HOURLY /ST 07:00 /TN "ULM checker" /TR "\"C:\path\to\python.exe\" \"C:\path\to\ulm-checker\check.py\" --notify"
```
Use `pythonw.exe` instead of `python.exe` if you don't want a console window to flash.

**Linux / macOS (cron)**, every hour from 7 to 22:

```cron
0 7-22 * * * cd /path/to/ulm-checker && /usr/bin/python3 check.py --notify
```
(The tool writes its own logs, so no redirect is needed. On Linux, cron needs `DISPLAY` and `DBUS_SESSION_BUS_ADDRESS` set for `notify-send` to show anything; a systemd user timer is easier there.)

## Command-line reference

The first run lists what's coming up and saves it as the starting point:

```
ULM checker, Sel 15 Dec 09:00 (Asia/Makassar)

PRESENSI (Portal Akademik): first check (1 class, 6 meetings read). Saved; next runs show only changes.
  opens     Manajemen Proyek TI, Pertemuan 15: Sel 15 Dec 10:00 to Sel 15 Dec 13:00
  missed?   Manajemen Proyek TI, Pertemuan 14 (closed Sen 07 Dec 13:00, status: Tanpa Keterangan)

E-LEARNING: first check (1 course, 5 activities read). Saved; next runs show only changes.
  Kam 17 Dec 08:00  Visualisasi Data: UAS VISDAT  (1d 23h left)
```

Every run after that prints only what's new, changed or gone:

```
ULM checker, Sel 15 Dec 11:30 (Asia/Makassar)

PRESENSI (Portal Akademik): 1 change since Sel 15 Dec 09:00
  CHANGED  Manajemen Proyek TI, Pertemuan 15: presensi upcoming -> open (until Sel 15 Dec 13:00)

E-LEARNING: 2 changes since Sel 15 Dec 09:00
  NEW      Visualisasi Data: Poster A3 (assign, due Rab 16 Dec 23:59)
  CHANGED  Visualisasi Data: UAS VISDAT: due date Kam 17 Dec 2026 08:00 -> Jum 18 Dec 2026 08:00

Full log: logs/run-20261215-113000.log
```
(From `python check.py --demo`, which uses sample data. Add `--all` to also see everything coming up.)

## What it reads

**E-learning (Moodle), course by course.** After signing in through SIMARI it:
1. Gets your course list (this semester's courses by default, `COURSES=all` for every course).
2. Opens each course page. If the course shows one section per page, it opens every section too, so nothing below the fold is missed.
3. Lists every activity (name, section, type, your completion tick).
4. Opens each activity that can carry a date (assignments, quizzes, forums, lessons, workshops, choices, feedback, database, SCORM, H5P, external tools) and reads its Opened / Due / Closes / Cut-off dates and, for assignments, the submission and grading status. English and Indonesian page labels both work.

Course pages don't show dates, which is why step 4 opens each activity. Resources and pages (files, links, labels) are listed but not opened. With 8 courses of about 30 activities each that's a few hundred page loads, spaced `REQUEST_DELAY` seconds apart (0.3 s by default).

If you only set `ELEARNING_ICAL_URL` (no login), it reads your calendar export instead. That has deadlines only, not every activity. With both set, the calendar is the fallback when the course scan fails.

**Presensi (Portal Akademik Mahasiswa > Presensi Kuliah).** After signing in through SIMARI it reads your class list (`/Presensi/krsGrid`), then the meeting list of every class (`/Presensi/presensiGrid/<class>`), and records each meeting's status (Hadir, Sakit, Tanpa Keterangan…), its presensi window and whether the portal lets you fill it in. The normal HTTP reader stays read-only. The optional check-in uses a separate browser action.

SIMARI itself only holds the login. E-learning has no presensi of its own, so presensi comes from Portal Akademik only.

## Signing in

For automatic sign-in, set both `SIMARI_USERNAME` (usually your NIM) and
`SIMARI_PASSWORD` in your environment or local `.env`. Run `python check.py` normally.

1. The checker tries the saved session first. If SIMARI asks for credentials, it opens a background browser, fills the SIMARI form and clicks Login once. SIMARI handles reCAPTCHA. The checker never reads or supplies a captcha token.
2. A successful sign-in saves ULM cookies in `state/session.json` and resumes the check. Both services share one automatic attempt per run.
3. If automatic sign-in fails or SIMARI requires interaction, run `python check.py --login` to sign in manually, then run `python check.py` again. The calendar backup still works if configured. Scheduled runs can try again, so correct or remove invalid credentials before leaving a schedule running.

For manual-only sign-in, leave the credentials blank and run `python check.py --login`.
The manual window uses `state/browser-profile`. Automatic sign-in uses a temporary profile.
Keep your session file and browser profile private. To stop automatic sign-in, remove the credentials. `--forget-login` deletes the session file only.

## What counts as a change

Each run is compared with the last saved one, item by item:

- **E-learning**: a new or removed activity, or a change in its name, section, type, opens/due/closes/cut-off date, submission status, grading status or completion tick.
- **Presensi**: a new or removed meeting, or a change in its status, its window state (upcoming, open, done, missed) or its open/close times.

Two things keep page errors from looking like changes. If a whole course fails to load, its old activities are kept as they were and the error is shown with `!`. If one activity page fails, that activity keeps its old dates and status. Nothing is reported as removed just because a page didn't load.

## Logs and saved state

Both live next to `check.py` unless you set `LOG_DIR` and `STATE_DIR`:

| File | What's in it |
|---|---|
| `logs/run-YYYYmmdd-HHMMSS.log` | Everything one run did: each course and section page it opened, every activity with all its fields, every presensi meeting with its status and window, and the changes it found. The newest `KEEP_LOGS` (200) are kept. |
| `logs/changes.jsonl` | Every change ever found, one JSON line each, with the time, so you have the full history. |
| `state/elearning-courses.json`, `state/presensi.json` (`state/elearning-calendar.json` when using the calendar link) | The last screening, which the next run compares against. Delete a file to start that check over from a fresh baseline. |
| `state/notified.json` | Which notifications were already sent, so you get each one once. |
| `state/session.json`, `state/browser-profile/` | Saved session and manual browser profile. Private. |

The logs and state hold your course names, deadlines and presensi records, but never your password. `.gitignore` already skips them.

## If something fails

- **"SIMARI's login page shows a captcha" or "needs a sign-in"**: your saved sign-in expired, or you haven't made one yet. Run `python check.py --login`.
- **The window says the login failed even with the right password**: reCAPTCHA v3 sometimes scores a browser that a program opened as suspicious. Try again in the same window; if it keeps happening, tell me and we'll look at another way.
- **The window doesn't open**: run `python -m pip install playwright`, and `python -m playwright install chromium` if you have neither Chrome nor Edge.
- **Anything else about the login**: run `python check.py --save-login-page login-page.html`. That saves SIMARI's login page (no password in it), which shows what the form looks like now.
- **A course shows 0 activities, or dates are missing**: open that run's log; it lists every page opened and what was found on it. The page layout may differ from what the parser expects.
- **"sent a web page instead of …"**: the sign-in didn't carry over to Portal Akademik. Try once more; if it keeps happening, the portal's login flow has changed.

## Tests

```bash
python -m unittest discover -s tests -v
```

## Files

```
ulm_checker/automation.py  notification routing and Discord delivery
check.py                 CLI entry point
ulm_checker/config.py    .env reader and settings
ulm_checker/sso.py       SAML hand-off, captcha detection, read-only session guard
ulm_checker/browser_login.py  automatic and manual sign-in
ulm_checker/saved_session.py  saving and reusing that sign-in
ulm_checker/courses.py   course-by-course e-learning scan
ulm_checker/elearning.py calendar link reader and Moodle helpers
ulm_checker/presensi.py  Portal Akademik presensi
ulm_checker/tracker.py   saved state, comparing runs, logs
ulm_checker/notify.py    desktop notifications
ulm_checker/cli.py       output, options, demo
tests/                   offline tests and sample data
```
