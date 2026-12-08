# SC Ticket Watch

> Unofficial, free, open-source Windows tray app that tells you the moment movie tickets open on the
> Star Cineplex website. Not affiliated with Star Cineplex.

**Features:** desktop notification + alert sound + in-app banner + one-click *Open Booking* - dark modern UI -
runs quietly in the system tray - starts with Windows - activity log - no account, no data leaves your PC.

**Install (easy):** download `SCTicketWatch_Setup.exe` from the *Releases* page, run it, done.
**Build yourself:** see the steps below / `build_exe.bat`, then `build_installer.bat` for the Setup file.
**Try the alerts:** click **Demo notification** in the app (or tray icon > *Send demo notification*).

Windows desktop app (Python + PySide6) that watches the Star Cineplex website and alerts you the moment
booking opens for a chosen movie (default: **Avengers: Doomsday**).

## How detection works
Several independent signals are combined into a 0-100 score and a level:

| Level | Meaning | Alert? |
|---|---|---|
| 0 Not listed | title not found on the site | no |
| 1 Listed | title found, but "Coming soon" / disabled / generic button only | no |
| 2 Possible | an enabled booking button/link is attached to the movie, nothing confirms it yet | after 2 consecutive checks |
| 3 Available | confirmed: real showtimes, seat-selection step, or structured data (JSON-LD / site JSON interface) says bookable | immediately |

Pages examined each check: home page, the site's "Now Showing / Advance Booking" section pages, the movie's own
detail/booking pages (only links that belong to the movie), and JSON interfaces the page's own scripts reference
(for JavaScript-loaded content). Nav bars, footers, cinema opening hours and neighbouring movies' buttons are ignored.
Alerts are de-duplicated and remembered across restarts.

## Politeness / safety
* Minimum 60 s between checks (default 120 s), conditional requests (ETag), exponential back-off on errors.
* Honours robots.txt. Never solves or bypasses CAPTCHAs / bot protection: if blocked, the app says so and backs off.

## Project layout
```
main.py                 entry point (GUI, --minimized, --diagnose)
sctw/engine.py          monitoring engine (thread, scheduling, back-off, watchdog)
sctw/fetcher.py         HTTP + robots.txt + block detection
sctw/parser.py          HTML/JSON evidence extraction
sctw/detector.py        scoring, change detection, de-duplicated alert decisions
sctw/notifier.py        Windows toast (tray), sound, bring-to-front
sctw/settings.py        persistent settings        sctw/database.py   SQLite history
sctw/startup.py         launch-on-Windows-startup  sctw/diagnose.py   site diagnostics
sctw/ui/                dark theme, widgets, main window, settings dialog
tests/                  simulated-website tests    tools/make_assets.py  sounds + icon generator
```
Data is stored in `%APPDATA%\SCTicketWatch` (settings.json, history.db, sctw.log).

## Tests
`python -m unittest discover -s tests -v` (25 tests, simulated website, no internet needed).

## Known limits
Written without being able to load starcineplex.com (it blocks automated requests), so the parser is
heuristic. Run **Settings > Advanced > Run site diagnostics** (or `python main.py --diagnose`) on your PC first.
If the site blocks automated access, no honest tool can monitor it; use the diagnostics report to see why.
