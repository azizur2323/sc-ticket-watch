"""Where the app keeps its files (settings, history, logs) and finds bundled assets."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from . import APP_ID


def data_dir() -> Path:
    """Per-user data folder. Windows: %APPDATA%\\SCTicketWatch"""
    override = os.environ.get("SCTW_DATA_DIR")
    if override:
        p = Path(override)
    elif os.name == "nt":
        p = Path(os.environ.get("APPDATA") or Path.home()) / APP_ID
    else:
        p = Path.home() / ".local" / "share" / APP_ID
    p.mkdir(parents=True, exist_ok=True)
    return p


def resource_path(relative: str) -> Path:
    """Path to a bundled file; works from source and inside a PyInstaller .exe."""
    base = getattr(sys, "_MEIPASS", None)
    root = Path(base) if base else Path(__file__).resolve().parent.parent
    return root / relative


def settings_file() -> Path:
    return data_dir() / "settings.json"


def database_file() -> Path:
    return data_dir() / "history.db"


def log_file() -> Path:
    return data_dir() / "sctw.log"
