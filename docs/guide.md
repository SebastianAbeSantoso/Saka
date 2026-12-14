# ULM Checker guide

[Back to the Windows quick start](../README.md#quick-start)

## Terminal setup

Run these commands from the project folder with Python 3.10 or newer. On systems where the Python 3 executable is called `python3`, use that name in place of `python`.

```sh
python -m pip install -r requirements.txt
python dashboard.py
```

The dashboard listens on `127.0.0.1`. Keep the private URL printed in the terminal to reopen your tab. Use `python dashboard.py --no-browser` to skip opening the browser or press Ctrl+C to stop the server. If Chrome and Edge are both unavailable, install Chromium with `python -m playwright install chromium`.

For updates, stop the running copy and back up `.env`, `state/` and `logs/` privately before replacing project files. Run only one scheduler for the same account. If you previously created a Windows scheduled task or cron job, disable it separately before enabling the dashboard schedule.

## What gets checked

- **Moodle** reads enrolled courses, sections and activities. It opens dated activities to collect opening, due, closing and cutoff times, as well as available submission and grading information. It never submits coursework. A full scan can take a while because each activity has its own page.
- **Calendar backup** provides deadlines only. In Moodle, open **Calendar → Export calendar**, choose the courses and date range, then copy the calendar URL. Paste it in **Pengaturan → Pembelajaran daring → URL ekspor kalender**. Select **Otomatis** for fallback or **Kalender** to use only the feed. Disable presensi separately if you want to run without SIMARI sign-in.
- **Portal Akademik** supplies meetings, attendance status and presensi windows. The checker compares each successful read with the previous snapshot. When a course fails, its previous activities are retained so a failed request does not look like mass removal.

## Schedule details

[Set, pause or delete a schedule](../README.md#scheduling) in the dashboard. Changes take effect when you save. **Hapus jadwal** takes effect as soon as you confirm it.

- Each time range starts its own interval. The end is exclusive. Use **00:00** as an end time for midnight. Split overnight hours into two ranges. Ranges cannot overlap.
- With day restrictions off, checks can run every day. With hour restrictions off, checks can run all day.
- For faster attendance checks, set **Pengaturan → Presensi → Pemeriksaan tambahan** to an interval shorter than the regular one. If both checks are due together, the full scan takes priority. The checker skips a scheduled slot while another job is running.
- If SIMARI requires manual attention, authenticated checks can pause. A configured calendar backup can continue. Sign in again and use **Periksa sekarang**.
- The dashboard manages its own recurring checks only. Removing a schedule does not delete an external scheduled task, stop a check already underway or revoke a meeting confirmation.

## Attendance

Use **Presensi** to review meetings and open **Portal Akademik** for manual check-in. **Buka portal saat presensi dibuka** is an optional convenience and may require a separate sign-in.

<details>
<summary>Experimental automatic Hadir</summary>

1. Open **Pengaturan → Presensi**. Enable **Periksa jadwal presensi** and **Tandai Hadir otomatis setelah saya mengonfirmasi pertemuan**. Save and run a check.
2. Only when attending the class, open the correct meeting and choose **Saya hadir · Konfirmasi**. An eligible self-service meeting can be confirmed starting 15 minutes before opening. Confirmation lasts up to 30 minutes and replaces any earlier pending confirmation.
3. Leave the checker running. It checks immediately and can recheck at opening and once per minute while waiting. Active schedule restrictions apply to these follow-up checks when scheduling is enabled. Manual checks can also process a pending confirmation.
4. If a fresh portal record allows check-in, the checker attempts Hadir once through a browser. Check Portal Akademik before the window closes. If the result is unverified, complete check-in manually.

**Batalkan konfirmasi** cancels a pending attempt. Turning off automatic Hadir and saving also clears confirmation. The browser flow was tested with synthetic forms. A live portal layout or extra confirmation step may differ.

</details>

## Notifications

Choose desktop alerts and event categories under **Pengaturan → Notifikasi**. Deadline reminders use the selected lead time and a second reminder three hours before the deadline.

For Discord, use a private channel where you can manage webhooks.

1. In Discord, open **Edit Channel → Integrations → Webhooks** and copy a webhook URL for that channel.
2. Under **Pengaturan → Discord**, paste the URL, enable delivery and select **Simpan pengaturan**.
3. Select **Kirim pesan uji** and confirm. A test can send even when routine alerts are off.

Anyone in the channel can read the alerts, which can include course titles, deadlines and grading or attendance changes. Failed deliveries are queued locally, up to 100 messages. Subsequent checks retry delivery. Saving with Discord disabled or replacing the webhook clears the queue.

## Privacy and storage

Manual sign-in saves a browser profile and session cookies. **Hapus sesi** removes the session file only. Remove saved credentials separately to stop automatic sign-in. Environment variables take precedence over saved values. See [the example configuration](../.env.example).

| Location | Contents |
| --- | --- |
| `.env` | Saved credentials, calendar URL, Discord webhook and checker options. Secrets are plain text. |
| `state/automation.json` | Dashboard schedule and alert preferences. |
| `state/session.json`, `state/browser-profile/` | Cookies and browser profile. Keep both private. |
| `state/elearning-*.json`, `state/presensi.json` | Last saved snapshots, used to detect changes. |
| `state/history.json`, `logs/changes.jsonl` | Recent checks and recorded changes. |
| `logs/run-*.log` | Detailed activity and attendance reads. Retention is controlled by `KEEP_LOGS`. |

Protect exported CSVs and logs when sharing diagnostics. Optional private illustrations in `ui/local-art/` are ignored by Git. Each tab uses a lowercase JPEG filename and a matching SVG mask in [ui/index.html](../ui/index.html).

## Command line

The dashboard handles everyday use. For scripts and diagnostics, run one command at a time from the project folder.

| Command | Purpose |
| --- | --- |
| `python check.py --demo` | Compare two offline sample runs. |
| `python check.py --login` | Open manual sign-in. |
| `python check.py` | Check both services and report changes. |
| `python check.py --all` | Include upcoming items. |
| `python check.py --only presensi` | Check attendance only. Use `--only elearning` for Moodle. |
| `python check.py --notify` | Enable desktop notifications for this run. |
| `python check.py --json` | Print structured results. |
| `python check.py --forget-login` | Remove the saved session file. |

The first successful run establishes a baseline. A failed check returns exit code 1. The dashboard and command line share local settings and records.

## Tests

```sh
python -m unittest discover -s tests -v
```

Tests use fixtures and mocked services. Set `TEST_CHROMIUM` to a local Chromium executable to include the offline browser form test. Moodle uses Beautiful Soup by default and supports an existing lxml installation as a fallback.
