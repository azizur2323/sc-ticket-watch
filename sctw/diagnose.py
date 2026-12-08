"""Site diagnostics: shows exactly what the app can and cannot see on the website.

Run from the app (Settings -> Run site diagnostics) or:   python main.py --diagnose
"""
from __future__ import annotations

import platform
import time
from urllib.parse import urlparse

from . import __version__
from .database import Database
from .detector import evaluate
from .engine import MonitorEngine
from .fetcher import Fetcher
from .settings import Settings, SettingsManager


def run_diagnostics(s: Settings) -> str:
    import tempfile
    from pathlib import Path

    out = [f"SC Ticket Watch {__version__} diagnostics - {time.strftime('%Y-%m-%d %H:%M:%S')}",
           f"Python {platform.python_version()} on {platform.platform()}",
           f"Site: {s.site_url}", f"Movie: {s.movie_title}", ""]
    with tempfile.TemporaryDirectory() as tmp:
        sm = SettingsManager(Path(tmp) / "s.json")
        sm.replace(s)
        db = Database(":memory:")
        fetcher = Fetcher(sm.get)
        host = urlparse(s.site_url).netloc

        ok, why = fetcher.robots_allows(s.site_url)
        out.append(f"robots.txt allows the home page: {'YES' if ok else 'NO - ' + why}")

        eng = MonitorEngine(sm, db, fetcher, request_gap=0.5)
        res = eng.run_cycle()
        out.append("")
        out.append("Requests made:")
        for p in res.pages:
            flag = "OK " if p["ok"] else "ERR"
            extra = f" [{p['kind']}] {p['error']}" if not p["ok"] else ""
            tag = " (JSON interface)" if p["api"] else (" (followed movie link)" if p["trusted"] else "")
            out.append(f"  {flag} HTTP {p['status'] or '---'}  {p['ms']:>5} ms  {p['url']}{tag}{extra}")
        out.append("")
        if not res.ok:
            out.append(f"RESULT: check failed -> {res.error_kind}: {res.error}")
            if res.error_kind == "blocked":
                out.append("The website refused automated access (bot protection). SC Ticket Watch will not "
                           "bypass this. Options: increase the interval, or ask Star Cineplex for an official feed.")
            elif res.error_kind == "connection":
                out.append("Could not reach the site. Check your internet connection / firewall / VPN.")
        else:
            v = res.verdict
            out.append(f"RESULT: {v.text}  (level {v.level}/3, score {v.score}/100)")
            for r in v.reasons:
                out.append(f"  - {r}")
            if v.booking_urls:
                out.append("Booking-style URLs found:")
                for u in v.booking_urls:
                    out.append(f"  {u}")
            if v.movie_urls:
                out.append("Movie-related links found:")
                for u in v.movie_urls[:6]:
                    out.append(f"  {u}")
            for w in res.warnings:
                out.append(f"WARNING: {w}")
        out.append("")
        out.append("Please send this report to whoever maintains the app if detection does not work.")
        fetcher.close()
        db.close()
    return "\n".join(out)
