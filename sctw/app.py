"""Application controller: wires engine, database, notifications, tray and windows together."""
from __future__ import annotations

import dataclasses
import logging
import os
import sys
import threading
import time

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPixmap, QBrush
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QMenu, QMessageBox, QPlainTextEdit,
                               QPushButton, QSystemTrayIcon, QVBoxLayout, QFileDialog)

from . import APP_NAME, startup
from .database import Database
from .diagnose import run_diagnostics
from .engine import MonitorEngine
from .notifier import NotificationManager
from .paths import data_dir, database_file, resource_path, settings_file
from .settings import SettingsManager
from .ui.main_window import MainWindow
from .ui.settings_dialog import SettingsDialog

log = logging.getLogger(__name__)


class Bridge(QObject):
    """Engine runs on its own thread; these signals hop safely onto the GUI thread."""
    event = Signal(dict)
    status = Signal(dict)
    alert = Signal(dict)
    diag = Signal(str)


def make_icon() -> QIcon:
    p = resource_path("assets/icon.png")
    if p.exists():
        ic = QIcon(str(p))
        if not ic.isNull():
            return ic
    pm = QPixmap(64, 64)
    pm.fill(QColor(0, 0, 0, 0))
    qp = QPainter(pm)
    qp.setRenderHint(QPainter.Antialiasing)
    qp.setBrush(QBrush(QColor("#ffb02e")))
    qp.drawEllipse(8, 8, 48, 48)
    qp.end()
    return QIcon(pm)


def dark_title_bar(widget) -> None:
    if os.name != "nt":
        return
    try:
        import ctypes
        hwnd = int(widget.winId())
        val = ctypes.c_int(1)
        for attr in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), 4)
    except Exception:
        pass


class AppController(QObject):
    def __init__(self, app: QApplication, force_minimized: bool = False):
        super().__init__()
        self.app = app
        self.settings = SettingsManager(settings_file())
        self.db = Database(database_file())
        self.db.prune(self.settings.get().history_retention_days)
        self.bridge = Bridge()
        self.icon = make_icon()

        self.engine = MonitorEngine(
            self.settings, self.db,
            on_event=lambda e: self.bridge.event.emit(e),
            on_status=lambda s: self.bridge.status.emit(s),
            on_alert=lambda a: self.bridge.alert.emit(a.to_dict()))

        poster = str(data_dir() / "poster.png")
        self.window = MainWindow(self.settings, self.icon, poster)
        self.tray = QSystemTrayIcon(self.icon, self)
        self.tray.setToolTip(APP_NAME)
        self.notifier = NotificationManager(self.tray, self.settings.get, self.show_window, self)
        self._build_tray_menu()
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()
        self._last_alert_url = ""

        w, b = self.window, self.bridge
        b.event.connect(self._on_event)
        b.status.connect(self._on_status)
        b.alert.connect(self._on_alert)
        b.diag.connect(self._show_diag)
        w.request_start.connect(self.engine.start)
        w.request_pause.connect(self.engine.pause)
        w.request_check.connect(self.engine.check_now)
        w.request_settings.connect(self.open_settings)
        w.request_open_url.connect(self.open_url)
        w.request_toggle_notifications.connect(lambda v: self._quick_set(desktop_notifications=v))
        w.request_toggle_sound.connect(lambda v: self._quick_set(sound_enabled=v))
        w.request_test.connect(self.test_alert)
        w.closing_to_tray.connect(self._tell_tray)

        w.sync_notification_switches()
        w.load_history(self.db.recent_events(300))
        w.set_status(self.engine.status())
        self._apply_startup_registration()

        # watchdog: monitoring must never silently stop
        self._watchdog = QTimer(self)
        self._watchdog.timeout.connect(self._watch)
        self._watchdog.start(15000)

        s = self.settings.get()
        hidden = (force_minimized or s.start_minimized) and self.tray.isVisible()
        if not hidden:
            self.show_window(first=True)
        if s.auto_start_monitoring:
            self.engine.start()
        self.db.add_event("control", "info", f"{APP_NAME} started")
        w.load_history(self.db.recent_events(300))

    # ------------------------------------------------------------------ tray
    def _build_tray_menu(self):
        m = QMenu()
        m.addAction("Open SC Ticket Watch", self.show_window)
        m.addSeparator()
        self.act_toggle = m.addAction("Pause monitoring", self._toggle_monitoring)
        m.addAction("Check now", self.engine.check_now)
        m.addAction("Send demo notification", self.test_alert)
        self.act_open = m.addAction("Open booking page", lambda: self.open_url(self._last_alert_url))
        self.act_open.setEnabled(False)
        m.addSeparator()
        m.addAction("Quit", self.quit)
        self._menu = m
        self.tray.setContextMenu(m)

    def _toggle_monitoring(self):
        (self.engine.start if self.engine.is_paused else self.engine.pause)()

    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_window()

    def _tell_tray(self):
        self.notifier.toast(APP_NAME, "Still monitoring in the background. Right-click the tray icon to quit.")

    # ------------------------------------------------------------------ window
    def show_window(self, first: bool = False):
        w = self.window
        w.showNormal()
        w.raise_()
        w.activateWindow()
        dark_title_bar(w)
        if first:
            w.fade_in()
        else:
            w.setWindowOpacity(1.0)

    # ------------------------------------------------------------------ engine signals
    def _on_event(self, ev: dict):
        self.window.add_event(ev)
        d = ev.get("data") or {}
        if ev["level"] == "error" and d.get("notify"):
            self.notifier.toast("SC Ticket Watch: monitoring problem", ev["message"], critical=True)

    def _on_status(self, st: dict):
        self.window.set_status(st)
        self.act_toggle.setText("Resume monitoring" if st.get("paused") else "Pause monitoring")
        self.tray.setToolTip(f"{APP_NAME} - {st.get('level_text', '')}")

    def _on_alert(self, alert: dict):
        self._last_alert_url = alert["booking_url"]
        self.act_open.setEnabled(bool(self._last_alert_url))
        self.window.show_alert(alert)
        self.notifier.alert(alert["title"], f"{alert['message']}\n{alert['booking_url']}", alert["booking_url"])

    def _watch(self):
        if self.engine.ensure_alive():
            self.window.add_event(self.db.add_event("watchdog", "error", "Monitoring was restarted by the watchdog"))
        self.window.set_status(self.engine.status())

    # ------------------------------------------------------------------ actions
    def open_url(self, url: str):
        self.notifier.stop_sound()
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def _quick_set(self, **kw):
        self.settings.update(**kw)
        self.window.sync_notification_switches()

    def test_alert(self):
        s = self.settings.get()
        url = s.site_url
        demo = {"kind": "available", "title": f"TEST: tickets available for {s.movie_title}",
                "message": "This is only a test of your notification settings.", "booking_url": url,
                "detected_at": time.time(), "level": 3, "score": 100, "reasons": [], "showtimes": []}
        self._on_alert(demo)

    def open_settings(self):
        s = self.settings.get()
        dlg = SettingsDialog(s, startup.is_supported(), self.window)
        dlg.test_sound.connect(lambda: self.notifier.play_sound(
            dataclasses.replace(s, **dlg.current_sound_settings())))
        dlg.clear_history.connect(self._clear_history)
        dlg.open_data_folder.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(data_dir()))))
        dlg.run_diagnostics.connect(lambda: self._run_diag(dlg.values()))
        dark_title_bar(dlg)
        if dlg.exec() == QDialog.Accepted:
            self.settings.update(**dlg.values())
            self._apply_startup_registration(warn=True)
            self.window.sync_notification_switches()
            self.engine.settings_changed()

    def _apply_startup_registration(self, warn: bool = False):
        want = self.settings.get().launch_on_startup
        if not startup.is_supported():
            return
        if startup.is_enabled() != want and not startup.set_enabled(want) and warn:
            QMessageBox.warning(self.window, APP_NAME, "Could not change the Windows startup setting.")

    def _clear_history(self):
        self.db.clear_history()
        self.window.load_history([])
        self.window.set_status(self.engine.status())

    def _run_diag(self, values: dict):
        s = dataclasses.replace(self.settings.get(), **values).validate()
        self.bridge.event.emit(self.db.add_event("control", "info", "Running site diagnostics..."))

        def work():
            try:
                txt = run_diagnostics(s)
            except Exception as exc:
                txt = f"Diagnostics failed: {exc!r}"
            self.bridge.diag.emit(txt)

        threading.Thread(target=work, daemon=True).start()

    def _show_diag(self, text: str):
        d = QDialog(self.window)
        d.setWindowTitle("Site diagnostics")
        d.resize(780, 520)
        lay = QVBoxLayout(d)
        box = QPlainTextEdit(text)
        box.setReadOnly(True)
        box.setStyleSheet("font-family: Consolas, monospace; font-size: 12px;")
        lay.addWidget(box)
        row = QHBoxLayout()
        row.addStretch(1)
        cp = QPushButton("Copy")
        cp.clicked.connect(lambda: QApplication.clipboard().setText(text))
        sv = QPushButton("Save report...")

        def save():
            path, _ = QFileDialog.getSaveFileName(d, "Save report", str(data_dir() / "diagnostics.txt"), "Text (*.txt)")
            if path:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(text)

        sv.clicked.connect(save)
        close = QPushButton("Close")
        close.clicked.connect(d.accept)
        for b in (cp, sv, close):
            row.addWidget(b)
        lay.addLayout(row)
        dark_title_bar(d)
        d.exec()

    # ------------------------------------------------------------------ shutdown
    def quit(self):
        self.window.allow_quit()
        self.notifier.stop_sound()
        self.engine.stop(3)
        self.tray.hide()
        self.db.close()
        self.app.quit()
