"""SC Ticket Watch entry point.

    python main.py                 start the app
    python main.py --minimized     start hidden in the system tray
    python main.py --diagnose      print a report of what the app can see on the website (no GUI)
"""
import logging
import os
import sys


def setup_logging():
    from sctw.paths import log_file
    from logging.handlers import RotatingFileHandler
    h = RotatingFileHandler(log_file(), maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[h])


def run_diagnose():
    from sctw.diagnose import run_diagnostics
    from sctw.paths import settings_file
    from sctw.settings import SettingsManager
    print(run_diagnostics(SettingsManager(settings_file()).get()))


def run_gui():
    from PySide6.QtCore import QLockFile
    from PySide6.QtWidgets import QApplication, QMessageBox
    from sctw import APP_ID, APP_NAME
    from sctw.paths import data_dir
    from sctw.ui import theme

    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SCTicketWatch.App")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyleSheet(theme.QSS)
    app.setQuitOnLastWindowClosed(False)       # keep monitoring in the tray

    lock = QLockFile(str(data_dir() / "app.lock"))   # prevents two copies (= duplicate alerts)
    if not lock.tryLock(200):
        QMessageBox.information(None, APP_NAME, "SC Ticket Watch is already running.\n"
                                "Look for its icon in the system tray (bottom-right of the taskbar).")
        return 0

    from sctw.app import AppController
    ctl = AppController(app, force_minimized="--minimized" in sys.argv)
    code = app.exec()
    lock.unlock()
    return code


if __name__ == "__main__":
    setup_logging()
    if "--diagnose" in sys.argv:
        run_diagnose()
        sys.exit(0)
    try:
        sys.exit(run_gui())
    except Exception:
        logging.exception("fatal")
        raise
