"""Notification manager: Windows toast (via the tray icon), alert sound, window focus."""
from __future__ import annotations

import logging
import os

from PySide6.QtCore import QObject, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from .paths import resource_path
from .settings import Settings

log = logging.getLogger(__name__)
try:
    import winsound
except ImportError:      # not Windows (only matters for development)
    winsound = None


class NotificationManager(QObject):
    def __init__(self, tray: QSystemTrayIcon, get_settings, show_window, parent=None):
        super().__init__(parent)
        self.tray = tray
        self.get_settings = get_settings
        self.show_window = show_window
        self._url = ""
        self._repeat_left = 0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._repeat_tick)
        tray.messageClicked.connect(self._clicked)

    # ---- helpers ------------------------------------------------------
    def sound_file(self, s: Settings) -> str:
        if s.sound_choice == "custom" and s.custom_sound_path and os.path.exists(s.custom_sound_path):
            return s.custom_sound_path
        name = s.sound_choice if s.sound_choice in ("chime", "pulse", "siren") else "chime"
        return str(resource_path(f"assets/sounds/{name}.wav"))

    def play_sound(self, s: Settings | None = None) -> None:
        s = s or self.get_settings()
        path = self.sound_file(s)
        try:
            if winsound is not None:
                winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
            else:
                QApplication.beep()
        except Exception:
            log.exception("sound failed")
            QApplication.beep()

    def stop_sound(self) -> None:
        self._timer.stop()
        self._repeat_left = 0
        if winsound is not None:
            try:
                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:
                pass

    def toast(self, title: str, message: str, url: str = "", critical=False) -> None:
        s = self.get_settings()
        if not s.desktop_notifications or not self.tray.isVisible():
            return
        self._url = url
        icon = QSystemTrayIcon.Critical if critical else QSystemTrayIcon.Information
        self.tray.showMessage(title, message, icon, 20000)

    # ---- the big one --------------------------------------------------
    def alert(self, title: str, message: str, url: str) -> None:
        s = self.get_settings()
        self.toast(title, message, url)
        if s.sound_enabled:
            self.play_sound(s)
            self._repeat_left = max(0, s.sound_repeat - 1)
            if self._repeat_left:
                self._timer.start(4500)
        if s.bring_to_front:
            self.show_window()
            QApplication.alert(QApplication.activeWindow() or QApplication.topLevelWidgets()[0], 0)

    def _repeat_tick(self) -> None:
        if self._repeat_left <= 0:
            self._timer.stop()
            return
        self._repeat_left -= 1
        self.play_sound()

    def _clicked(self) -> None:
        self.stop_sound()
        if self._url:
            QDesktopServices.openUrl(QUrl(self._url))
        else:
            self.show_window()
