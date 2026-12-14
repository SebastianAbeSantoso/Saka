# ULM Checker

![ULM Checker with calendar, checkmark and notification icons](docs/cover.svg)

Track Moodle deadlines and Portal Akademik attendance in one local dashboard. See what changed since your last check, from a new assignment to a class opening for presensi.

**[Download ZIP](https://github.com/SebastianAbeSantoso/ULM-simari-checker/archive/refs/heads/main.zip)** · [Quick start](#quick-start) · [Scheduling](#scheduling) · [Troubleshooting](#troubleshooting) · [Technical guide](docs/guide.md)

## Quick start

On Windows, install [Python 3.10 or newer](https://www.python.org/downloads/windows/) with pip and have Chrome or Edge available.

1. **Extract the ZIP** and double-click **[Start-Checker.bat](Start-Checker.bat)** inside the folder. The launcher checks dependencies, installs missing packages and opens the dashboard in your browser.
2. **Sign in** through **Pengaturan → Akun SIMARI → Masuk manual**. Complete the SIMARI sign-in in the window that opens.
3. **Select Periksa sekarang**. Open **Riwayat** to see the result. The first check saves a baseline. Later checks show what changed.

> [!TIP]
> Want to look around first? Select **Lihat contoh** under the page title. Select **Kembali** to return to your own data. Sample mode leaves any existing schedule running.

## Scheduling

Open **Pengaturan → Pemeriksaan otomatis**. The dashboard handles scheduling without Windows Task Scheduler.

| Action | In the dashboard |
| --- | --- |
| Start automatic checks | Turn on **Jalankan sesuai jadwal**, choose **Periksa setiap** and select **Simpan pengaturan**. |
| Pick class days or hours | Enable **Batasi hari pemeriksaan** or **Batasi jam pemeriksaan**. Use **+ Tambah rentang waktu** for a second time range. Save your changes. |
| Pause and keep your settings | Turn off **Jalankan sesuai jadwal** and save. Turn it back on and save to resume. |
| Delete the schedule | Select **Hapus jadwal** and confirm. This resets days, hours and intervals, including extra presensi checks. Your account, alerts and history stay intact. |

For example, choose **30 menit**, select **Sen** through **Jum**, and set **07:00–17:00**. Checks run at 07:00, 07:30 and every half hour through 16:30 on weekdays. The default time zone is WITA.

**Keep the terminal window open and your computer awake.** You can close the browser tab. Closing the terminal stops the checker. After restarting your computer, double-click `Start-Checker.bat` again to use your saved schedule.

## Where to find things

| Dashboard | What you can do |
| --- | --- |
| **Ringkasan** | Check the next run, upcoming deadlines and open presensi windows. |
| **Aktivitas** | Search coursework, filter by status and export the results as CSV. |
| **Presensi** | See upcoming meetings, attendance records and the time left to check in. |
| **Riwayat** | Compare old and new deadlines, review errors and export changes or checks. |
| **Pengaturan** | Manage sign-in, schedules, Moodle, presensi, desktop notifications and Discord. |

> [!IMPORTANT]
> **Attendance is read-only by default.** Automatic Hadir is experimental and requires confirmation for each meeting you attend. Pausing or deleting a schedule leaves a pending confirmation active. Use **Batalkan konfirmasi** on that meeting to cancel before an attempt. Always verify the result in Portal Akademik. [How confirmation works](docs/guide.md#attendance)

## Troubleshooting

- **Closed the tab?** Reopen the private link in the running terminal. If you closed the terminal too, run `Start-Checker.bat` again.
- **Sign-in expired?** Open **Pengaturan → Akun SIMARI → Masuk manual**, sign in again and select **Periksa sekarang**.
- **Missing a deadline or meeting?** Check **Riwayat** for errors. A failed check can leave the last successful data on screen.
- **Using macOS or Linux?** See [terminal setup](docs/guide.md#terminal-setup).

ULM Checker is an unofficial student project. Keep the dashboard link and project folder private. If you save a password, calendar URL or Discord webhook, the checker stores it in plain text in `.env`. Manual sign-in lets you leave the password blank.

[Notifications and Discord](docs/guide.md#notifications) · [Privacy and storage](docs/guide.md#privacy-and-storage) · [CLI commands](docs/guide.md#command-line) · [Tests](docs/guide.md#tests)
