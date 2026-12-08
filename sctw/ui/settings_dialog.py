"""Settings dialog."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox,
                               QTabWidget, QVBoxLayout, QWidget)

from ..settings import MAX_INTERVAL, MIN_INTERVAL, Settings


def _page() -> tuple[QWidget, QFormLayout]:
    w = QWidget()
    f = QFormLayout(w)
    f.setContentsMargins(8, 16, 8, 8)
    f.setVerticalSpacing(14)
    f.setHorizontalSpacing(18)
    f.setLabelAlignment(Qt.AlignLeft)
    return w, f


class SettingsDialog(QDialog):
    clear_history = Signal()
    test_sound = Signal()
    open_data_folder = Signal()
    run_diagnostics = Signal()

    def __init__(self, s: Settings, startup_supported: bool, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(560)
        self._s = s
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        lay.addWidget(tabs)

        # ---- Monitoring
        w, f = _page()
        self.interval = QSpinBox()
        self.interval.setRange(MIN_INTERVAL, MAX_INTERVAL)
        self.interval.setSingleStep(30)
        self.interval.setSuffix(" seconds")
        self.interval.setValue(s.interval_seconds)
        f.addRow("Check every", self.interval)
        hint = QLabel(f"Safe range {MIN_INTERVAL}-{MAX_INTERVAL}s. Faster than 60s is not allowed so the "
                      "website is not overloaded.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        f.addRow("", hint)
        self.adaptive = QCheckBox("Check faster shortly before the expected opening time")
        self.adaptive.setChecked(s.adaptive_polling)
        f.addRow(self.adaptive)
        self.open_time = QLineEdit(s.expected_open_time)
        self.open_time.setPlaceholderText("optional - e.g. 2026-12-10 10:00 (your local time)")
        f.addRow("Expected opening", self.open_time)
        self.fast = QSpinBox()
        self.fast.setRange(MIN_INTERVAL, MAX_INTERVAL)
        self.fast.setSuffix(" seconds")
        self.fast.setValue(s.fast_interval_seconds)
        f.addRow("Fast interval", self.fast)
        self.window_h = QSpinBox()
        self.window_h.setRange(1, 48)
        self.window_h.setSuffix(" hours before")
        self.window_h.setValue(s.adaptive_window_hours)
        f.addRow("Fast window", self.window_h)
        self.timeout = QSpinBox()
        self.timeout.setRange(5, 60)
        self.timeout.setSuffix(" seconds")
        self.timeout.setValue(s.request_timeout)
        f.addRow("Request timeout", self.timeout)
        tabs.addTab(w, "Monitoring")

        # ---- Notifications
        w, f = _page()
        self.desktop = QCheckBox("Show desktop notifications")
        self.desktop.setChecked(s.desktop_notifications)
        f.addRow(self.desktop)
        self.sound = QCheckBox("Play alert sound")
        self.sound.setChecked(s.sound_enabled)
        f.addRow(self.sound)
        self.sound_choice = QComboBox()
        for key, label in (("chime", "Chime"), ("pulse", "Pulse"), ("siren", "Siren (loud)"),
                           ("custom", "Custom .wav file...")):
            self.sound_choice.addItem(label, key)
        self.sound_choice.setCurrentIndex(max(0, self.sound_choice.findData(s.sound_choice)))
        row = QHBoxLayout()
        row.addWidget(self.sound_choice, 1)
        tb = QPushButton("Test")
        tb.clicked.connect(self._test)
        row.addWidget(tb)
        f.addRow("Alert sound", row)
        self.custom = QLineEdit(s.custom_sound_path)
        self.custom.setPlaceholderText("Choose a .wav file")
        br = QPushButton("Browse...")
        br.clicked.connect(self._browse)
        crow = QHBoxLayout()
        crow.addWidget(self.custom, 1)
        crow.addWidget(br)
        f.addRow("Custom sound", crow)
        self.repeat = QSpinBox()
        self.repeat.setRange(1, 10)
        self.repeat.setSuffix(" time(s)")
        self.repeat.setValue(s.sound_repeat)
        f.addRow("Repeat sound", self.repeat)
        self.front = QCheckBox("Bring the window to the front when tickets are found")
        self.front.setChecked(s.bring_to_front)
        f.addRow(self.front)
        self.newshows = QCheckBox("Also alert when new booking links / showtimes are added later")
        self.newshows.setChecked(s.alert_on_new_showtimes)
        f.addRow(self.newshows)
        tabs.addTab(w, "Notifications")

        # ---- System
        w, f = _page()
        self.auto = QCheckBox("Start monitoring automatically when the app opens")
        self.auto.setChecked(s.auto_start_monitoring)
        f.addRow(self.auto)
        self.startup = QCheckBox("Launch SC Ticket Watch when Windows starts")
        self.startup.setChecked(s.launch_on_startup)
        self.startup.setEnabled(startup_supported)
        if not startup_supported:
            self.startup.setToolTip("Only available on Windows")
        f.addRow(self.startup)
        self.tray = QCheckBox("Minimize to the system tray (keeps monitoring in the background)")
        self.tray.setChecked(s.minimize_to_tray)
        f.addRow(self.tray)
        self.start_min = QCheckBox("Start minimized to the tray")
        self.start_min.setChecked(s.start_minimized)
        f.addRow(self.start_min)
        self.retention = QSpinBox()
        self.retention.setRange(1, 3650)
        self.retention.setSuffix(" days")
        self.retention.setValue(s.history_retention_days)
        f.addRow("Keep history for", self.retention)
        clr = QPushButton("Clear monitoring history...")
        clr.clicked.connect(self._clear)
        f.addRow(clr)
        folder = QPushButton("Open data folder")
        folder.clicked.connect(self.open_data_folder)
        f.addRow(folder)
        tabs.addTab(w, "System")

        # ---- Advanced
        w, f = _page()
        self.url = QLineEdit(s.site_url)
        f.addRow("Website", self.url)
        self.title = QLineEdit(s.movie_title)
        f.addRow("Movie title", self.title)
        self.aliases = QLineEdit(", ".join(s.title_aliases))
        self.aliases.setPlaceholderText("other spellings, separated by commas")
        f.addRow("Other spellings", self.aliases)
        self.extra = QPlainTextEdit("\n".join(s.extra_urls))
        self.extra.setPlaceholderText("Optional extra pages to watch, one web address per line")
        self.extra.setFixedHeight(70)
        f.addRow("Extra pages", self.extra)
        self.crawl = QCheckBox("Also check the site's 'Now Showing / Advance Booking' pages")
        self.crawl.setChecked(s.crawl_sections)
        f.addRow(self.crawl)
        self.robots = QCheckBox("Respect robots.txt (recommended)")
        self.robots.setChecked(s.respect_robots)
        f.addRow(self.robots)
        self.confirm = QSpinBox()
        self.confirm.setRange(1, 5)
        self.confirm.setValue(s.confirm_checks)
        f.addRow("Checks to confirm an unconfirmed booking button", self.confirm)
        diag = QPushButton("Run site diagnostics...")
        diag.clicked.connect(self.run_diagnostics)
        f.addRow(diag)
        tabs.addTab(w, "Advanced")

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save")
        save.setObjectName("primary")
        save.clicked.connect(self.accept)
        btns.addWidget(cancel)
        btns.addWidget(save)
        lay.addLayout(btns)

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose alert sound", "", "WAV audio (*.wav)")
        if path:
            self.custom.setText(path)
            self.sound_choice.setCurrentIndex(self.sound_choice.findData("custom"))

    def _test(self):
        self.test_sound.emit()

    def _clear(self):
        if QMessageBox.question(self, "Clear history",
                                "Delete the whole activity history and check counters?\n"
                                "(You will not be re-alerted about tickets you were already told about.)"
                                ) == QMessageBox.Yes:
            self.clear_history.emit()

    def current_sound_settings(self) -> dict:
        return {"sound_choice": self.sound_choice.currentData(), "custom_sound_path": self.custom.text().strip()}

    def values(self) -> dict:
        return dict(
            interval_seconds=self.interval.value(), adaptive_polling=self.adaptive.isChecked(),
            expected_open_time=self.open_time.text().strip(), fast_interval_seconds=self.fast.value(),
            adaptive_window_hours=self.window_h.value(), request_timeout=self.timeout.value(),
            desktop_notifications=self.desktop.isChecked(), sound_enabled=self.sound.isChecked(),
            sound_repeat=self.repeat.value(), bring_to_front=self.front.isChecked(),
            alert_on_new_showtimes=self.newshows.isChecked(),
            auto_start_monitoring=self.auto.isChecked(), launch_on_startup=self.startup.isChecked(),
            minimize_to_tray=self.tray.isChecked(), start_minimized=self.start_min.isChecked(),
            history_retention_days=self.retention.value(),
            site_url=self.url.text().strip(), movie_title=self.title.text().strip(),
            title_aliases=[a.strip() for a in self.aliases.text().split(",") if a.strip()],
            extra_urls=[u.strip() for u in self.extra.toPlainText().splitlines() if u.strip()],
            crawl_sections=self.crawl.isChecked(), respect_robots=self.robots.isChecked(),
            confirm_checks=self.confirm.value(), **self.current_sound_settings())
