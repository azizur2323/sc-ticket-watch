"""Persistent user settings (JSON file in the user's data folder)."""
from __future__ import annotations

import copy
import json
import logging
import os
import threading
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional

log = logging.getLogger(__name__)

MIN_INTERVAL = 60        # hard safety floor (seconds)
MAX_INTERVAL = 3600
DEFAULT_INTERVAL = 120
MIN_TIMEOUT, MAX_TIMEOUT = 5, 60


@dataclass
class Settings:
    # ---- what to watch -------------------------------------------------
    site_url: str = "https://starcineplex.com/"
    movie_title: str = "Avengers: Doomsday"
    title_aliases: List[str] = field(default_factory=lambda: ["Avengers Doomsday"])
    extra_urls: List[str] = field(default_factory=list)   # optional pages to also watch
    crawl_sections: bool = True        # follow "Now Showing / Advance Booking" pages
    # ---- polling -------------------------------------------------------
    interval_seconds: int = DEFAULT_INTERVAL
    adaptive_polling: bool = True
    expected_open_time: str = ""       # "YYYY-MM-DD HH:MM" local time (optional)
    adaptive_window_hours: int = 3
    fast_interval_seconds: int = MIN_INTERVAL
    request_timeout: int = 20
    respect_robots: bool = True
    confirm_checks: int = 2            # consecutive checks needed for a "possible" alert
    user_agent: str = "Mozilla/5.0 (compatible; SCTicketWatch/1.0; personal availability checker)"
    # ---- notifications -------------------------------------------------
    desktop_notifications: bool = True
    sound_enabled: bool = True
    sound_choice: str = "chime"        # chime | pulse | siren | custom
    custom_sound_path: str = ""
    sound_repeat: int = 3
    bring_to_front: bool = True
    alert_on_new_showtimes: bool = True
    # ---- system --------------------------------------------------------
    auto_start_monitoring: bool = True
    launch_on_startup: bool = False
    minimize_to_tray: bool = True
    start_minimized: bool = False
    history_retention_days: int = 90

    def validate(self) -> "Settings":
        self.interval_seconds = _clamp(self.interval_seconds, MIN_INTERVAL, MAX_INTERVAL, DEFAULT_INTERVAL)
        self.fast_interval_seconds = _clamp(self.fast_interval_seconds, MIN_INTERVAL, MAX_INTERVAL, MIN_INTERVAL)
        self.request_timeout = _clamp(self.request_timeout, MIN_TIMEOUT, MAX_TIMEOUT, 20)
        self.adaptive_window_hours = _clamp(self.adaptive_window_hours, 1, 48, 3)
        self.confirm_checks = _clamp(self.confirm_checks, 1, 5, 2)
        self.sound_repeat = _clamp(self.sound_repeat, 1, 10, 3)
        self.history_retention_days = _clamp(self.history_retention_days, 1, 3650, 90)
        self.site_url = (self.site_url or "").strip() or "https://starcineplex.com/"
        if not self.site_url.lower().startswith(("http://", "https://")):
            self.site_url = "https://" + self.site_url
        self.movie_title = (self.movie_title or "").strip() or "Avengers: Doomsday"
        self.title_aliases = [a.strip() for a in self.title_aliases if a and a.strip()]
        self.extra_urls = [u.strip() for u in self.extra_urls
                           if u and u.strip().lower().startswith(("http://", "https://"))]
        if self.sound_choice not in ("chime", "pulse", "siren", "custom"):
            self.sound_choice = "chime"
        if not self.user_agent.strip():
            self.user_agent = Settings().user_agent
        return self

    def expected_open_epoch(self) -> Optional[float]:
        txt = (self.expected_open_time or "").strip()
        if not txt:
            return None
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
            try:
                return datetime.strptime(txt, fmt).timestamp()
            except ValueError:
                continue
        return None


def _clamp(value, lo, hi, default):
    try:
        v = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


class SettingsManager:
    """Thread-safe holder. get() returns a snapshot, so the engine never sees half-edited values."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._settings = Settings()
        self._listeners: List[Callable[[Settings], None]] = []
        self.load()

    def load(self) -> None:
        with self._lock:
            s = Settings()
            try:
                if self.path.exists():
                    raw = json.loads(self.path.read_text(encoding="utf-8"))
                    known = {f.name for f in fields(Settings)}
                    for k, v in raw.items():
                        if k in known:
                            setattr(s, k, v)
            except Exception as exc:   # corrupt file must never stop the app
                log.warning("Could not read settings (%s). Using defaults.", exc)
                try:
                    self.path.replace(self.path.with_suffix(".corrupt.json"))
                except Exception:
                    pass
            self._settings = s.validate()

    def get(self) -> Settings:
        with self._lock:
            return copy.deepcopy(self._settings)

    def update(self, **changes) -> Settings:
        with self._lock:
            s = copy.deepcopy(self._settings)
            for k, v in changes.items():
                if hasattr(s, k):
                    setattr(s, k, v)
            self._settings = s.validate()
            self._save_locked()
            snap = copy.deepcopy(self._settings)
        for cb in list(self._listeners):
            try:
                cb(snap)
            except Exception:
                log.exception("settings listener failed")
        return snap

    def replace(self, new: Settings) -> Settings:
        return self.update(**asdict(new))

    def on_change(self, cb: Callable[[Settings], None]) -> None:
        self._listeners.append(cb)

    def _save_locked(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self._settings), indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)
