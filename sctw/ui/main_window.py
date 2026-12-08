"""Main dashboard window."""
from __future__ import annotations

import time

from PySide6.QtCore import QEvent, QPropertyAnimation, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QMainWindow, QPushButton, QToolButton,
                               QVBoxLayout, QWidget)

from . import theme
from .widgets import AlertBanner, Pill, PosterWidget, StatusDot, card

LEVEL_COLORS = {"info": theme.MUTED, "change": theme.BLUE, "warn": theme.ACCENT,
                "error": theme.RED, "alert": theme.GREEN}
KIND_ICONS = {"check": "\u2022", "alert": "\u2605", "error": "\u26A0", "warning": "\u26A0",
              "recovered": "\u2714", "control": "\u25B6", "rearmed": "\u21BB", "page_changed": "\u0394"}


def fmt_ts(ts, with_date=False) -> str:
    if not ts:
        return "-"
    t = time.localtime(ts)
    return time.strftime("%d %b %H:%M:%S" if with_date else "%H:%M:%S", t)


class MainWindow(QMainWindow):
    request_start = Signal()
    request_pause = Signal()
    request_check = Signal()
    request_settings = Signal()
    request_toggle_notifications = Signal(bool)
    request_toggle_sound = Signal(bool)
    request_test = Signal()
    request_open_url = Signal(str)
    closing_to_tray = Signal()

    def __init__(self, settings_mgr, icon: QIcon, poster_path: str = ""):
        super().__init__()
        self.settings_mgr = settings_mgr
        self.setWindowTitle("SC Ticket Watch")
        self.setWindowIcon(icon)
        self.resize(1080, 700)
        self.setMinimumSize(900, 600)
        self._status: dict = {}
        self._allow_quit = False
        self._events: list = []

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(28, 22, 28, 24)
        outer.setSpacing(16)

        # ---------------- header ----------------
        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(icon.pixmap(34, 34))
        name = QLabel("SC Ticket Watch")
        name.setObjectName("appname")
        head.addWidget(logo)
        head.addWidget(name)
        head.addStretch(1)
        self.dot = StatusDot()
        self.status_text = QLabel("Idle")
        self.status_text.setStyleSheet("font-weight:600;")
        head.addWidget(self.dot)
        head.addWidget(self.status_text)
        head.addSpacing(14)
        self.settings_btn = QToolButton()
        self.settings_btn.setText("\u2699")
        self.settings_btn.setToolTip("Settings")
        self.settings_btn.setCursor(Qt.PointingHandCursor)
        self.settings_btn.clicked.connect(self.request_settings)
        head.addWidget(self.settings_btn)
        outer.addLayout(head)

        # ---------------- problem bar + alert banner ----------------
        self.errbar = QFrame()
        self.errbar.setObjectName("errbar")
        eb = QHBoxLayout(self.errbar)
        eb.setContentsMargins(16, 10, 16, 10)
        self.err_label = QLabel("")
        self.err_label.setWordWrap(True)
        eb.addWidget(self.err_label, 1)
        self.errbar.hide()
        outer.addWidget(self.errbar)

        self.banner = AlertBanner()
        self.banner.open_clicked.connect(self.request_open_url)
        outer.addWidget(self.banner)

        # ---------------- body ----------------
        body = QHBoxLayout()
        body.setSpacing(16)
        outer.addLayout(body, 1)

        left = QVBoxLayout()
        left.setSpacing(16)
        body.addLayout(left, 0)

        # movie card
        mc = card()
        mc.setFixedWidth(440)
        ml = QHBoxLayout(mc)
        ml.setContentsMargins(20, 20, 20, 20)
        ml.setSpacing(20)
        self.poster = PosterWidget(settings_mgr.get().movie_title, poster_path)
        ml.addWidget(self.poster, 0, Qt.AlignTop)
        info = QVBoxLayout()
        info.setSpacing(8)
        self.movie_title = QLabel(settings_mgr.get().movie_title)
        self.movie_title.setObjectName("movietitle")
        self.movie_title.setWordWrap(True)
        self.pill = Pill("NOT AVAILABLE")
        pill_row = QHBoxLayout()
        pill_row.addWidget(self.pill)
        pill_row.addStretch(1)
        self.site_state = QLabel("Not checked yet")
        self.site_state.setObjectName("muted")
        self.site_state.setWordWrap(True)
        info.addWidget(self.movie_title)
        info.addLayout(pill_row)
        info.addWidget(self.site_state)
        info.addSpacing(6)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(7)
        self.val = {}
        for r, (key, label) in enumerate([("last", "Last checked"), ("next", "Next check"),
                                          ("ok", "Successful checks"), ("fail", "Failed checks"),
                                          ("lastok", "Last success")]):
            l = QLabel(label)
            l.setObjectName("muted")
            v = QLabel("-")
            v.setObjectName("statvalue")
            grid.addWidget(l, r, 0)
            grid.addWidget(v, r, 1)
            self.val[key] = v
        info.addLayout(grid)
        info.addStretch(1)
        ml.addLayout(info, 1)
        left.addWidget(mc)

        # controls
        cc = card()
        cl = QVBoxLayout(cc)
        cl.setContentsMargins(20, 16, 20, 18)
        t = QLabel("MONITORING CONTROLS")
        t.setObjectName("sectiontitle")
        cl.addWidget(t)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.start_btn = QPushButton("\u25B6  Start Monitoring")
        self.start_btn.setObjectName("primary")
        self.pause_btn = QPushButton("\u23F8  Pause Monitoring")
        self.check_btn = QPushButton("\u21BB  Check Now")
        for b in (self.start_btn, self.pause_btn, self.check_btn):
            b.setCursor(Qt.PointingHandCursor)
            row.addWidget(b)
        self.start_btn.clicked.connect(self.request_start)
        self.pause_btn.clicked.connect(self.request_pause)
        self.check_btn.clicked.connect(self.request_check)
        cl.addLayout(row)
        left.addWidget(cc)

        # notification status
        nc = card()
        nl = QVBoxLayout(nc)
        nl.setContentsMargins(20, 16, 20, 18)
        t2 = QLabel("NOTIFICATION STATUS")
        t2.setObjectName("sectiontitle")
        nl.addWidget(t2)
        nrow = QHBoxLayout()
        self.notif_cb = QCheckBox("Desktop notifications")
        self.sound_cb = QCheckBox("Sound")
        self.notif_cb.toggled.connect(self.request_toggle_notifications)
        self.sound_cb.toggled.connect(self.request_toggle_sound)
        self.test_btn = QPushButton("\u25B6  Demo notification")
        self.test_btn.setToolTip("Simulates the real ticket alert: banner, Windows notification and sound")
        self.test_btn.clicked.connect(self.request_test)
        nrow.addWidget(self.notif_cb)
        nrow.addSpacing(10)
        nrow.addWidget(self.sound_cb)
        nrow.addStretch(1)
        nrow.addWidget(self.test_btn)
        nl.addLayout(nrow)
        self.notif_state = QLabel("")
        self.notif_state.setObjectName("muted")
        nl.addWidget(self.notif_state)
        left.addWidget(nc)
        left.addStretch(1)

        # activity log
        ac = card()
        al = QVBoxLayout(ac)
        al.setContentsMargins(20, 16, 14, 16)
        top = QHBoxLayout()
        t3 = QLabel("ACTIVITY LOG")
        t3.setObjectName("sectiontitle")
        top.addWidget(t3)
        top.addStretch(1)
        self.filter = QComboBox()
        self.filter.addItems(["All activity", "Changes & alerts", "Errors"])
        self.filter.currentIndexChanged.connect(self._refill_log)
        top.addWidget(self.filter)
        al.addLayout(top)
        self.log = QListWidget()
        self.log.setUniformItemSizes(False)
        self.log.setWordWrap(True)
        self.log.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.log.itemDoubleClicked.connect(self._log_double_click)
        al.addWidget(self.log, 1)
        hint = QLabel("Double-click a line that has a link to open it.")
        hint.setObjectName("muted")
        al.addWidget(hint)
        body.addWidget(ac, 1)

        # countdown refresh
        self._tick = QTimer(self)
        self._tick.timeout.connect(self._refresh_countdown)
        self._tick.start(1000)

        self.setWindowOpacity(0.0)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(350)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)

    # ------------------------------------------------------------------ public API
    def fade_in(self):
        self._fade.start()

    def sync_notification_switches(self):
        s = self.settings_mgr.get()
        for cb, val in ((self.notif_cb, s.desktop_notifications), (self.sound_cb, s.sound_enabled)):
            cb.blockSignals(True)
            cb.setChecked(val)
            cb.blockSignals(False)
        self.movie_title.setText(s.movie_title)
        self.poster.set_title(s.movie_title)
        self.notif_state.setText(
            f"Desktop notifications: {'ENABLED' if s.desktop_notifications else 'DISABLED'}   |   "
            f"Sound: {'ENABLED' if s.sound_enabled else 'DISABLED'}")

    def load_history(self, events: list):
        self._events = list(events)[-500:]
        self._refill_log()

    def add_event(self, ev: dict):
        self._events.append(ev)
        self._events = self._events[-500:]
        if self._passes(ev):
            self._append_item(ev)
            self.log.scrollToBottom()

    def show_alert(self, alert: dict):
        strong = alert["kind"] in ("available", "confirmed", "update")
        shows = (" Showtimes: " + ", ".join(alert["showtimes"][:5])) if alert.get("showtimes") else ""
        detail = (f"Detected at {fmt_ts(alert['detected_at'], True)}.{shows}\n"
                  f"Booking URL: {alert['booking_url']}")
        self.banner.show_alert(alert["title"], detail, alert["booking_url"], strong)

    def set_status(self, st: dict):
        self._status = st
        state, level = st.get("state", "idle"), st.get("level", 0)
        running = st.get("running")
        # header indicator
        table = {"monitoring": ("Monitoring", theme.GREEN, True), "paused": ("Paused", theme.ACCENT, False),
                 "idle": ("Idle", theme.MUTED, False), "offline": ("Offline - retrying", theme.RED, True),
                 "error": ("Problem - retrying", theme.RED, True), "blocked": ("Blocked by website", theme.RED, False)}
        txt, col, act = table.get(state, ("Idle", theme.MUTED, False))
        if st.get("checking"):
            txt += " (checking...)"
        self.dot.set_state(col, act)
        self.status_text.setText(txt)
        # movie pill
        if level >= 3:
            self.pill.setText("TICKETS AVAILABLE")
            self.pill.set_style(theme.GREEN)
        elif level == 2:
            self.pill.setText("POSSIBLY AVAILABLE")
            self.pill.set_style(theme.ACCENT)
        elif running and state in ("monitoring", "offline", "error"):
            self.pill.setText("MONITORING")
            self.pill.set_style(theme.BLUE)
        else:
            self.pill.setText("NOT AVAILABLE")
            self.pill.set_style(theme.MUTED)
        self.site_state.setText(st.get("level_text", ""))
        self.val["last"].setText(fmt_ts(st.get("last_check_ts")))
        self.val["ok"].setText(str(st.get("success_count", 0)))
        self.val["fail"].setText(str(st.get("fail_count", 0)))
        self.val["lastok"].setText(fmt_ts(st.get("last_success_ts"), True))
        # buttons
        self.start_btn.setEnabled(not running)
        self.pause_btn.setEnabled(bool(running))
        self.check_btn.setEnabled(not st.get("checking"))
        # problem bar
        if st.get("consecutive_failures", 0) > 0 and st.get("last_error"):
            n = st["consecutive_failures"]
            self.err_label.setText(f"\u26A0  Monitoring problem ({n} failed check{'s' if n != 1 else ''} in a row): "
                                   f"{st['last_error']}  - the app keeps retrying automatically.")
            self.errbar.show()
        else:
            self.errbar.hide()
        self._refresh_countdown()

    # ------------------------------------------------------------------ internals
    def _refresh_countdown(self):
        nxt = self._status.get("next_check_ts")
        if self._status.get("paused") or not nxt:
            self.val["next"].setText("Paused" if self._status.get("paused") else "-")
            return
        left = max(0, int(nxt - time.time()))
        self.val["next"].setText(f"{fmt_ts(nxt)}  (in {left // 60}:{left % 60:02d})")

    def _passes(self, ev: dict) -> bool:
        f = self.filter.currentIndex()
        if f == 0:
            return True
        if f == 1:
            return ev["level"] in ("change", "alert", "warn")
        return ev["level"] == "error"

    def _refill_log(self):
        self.log.clear()
        for ev in self._events:
            if self._passes(ev):
                self._append_item(ev)
        self.log.scrollToBottom()

    def _append_item(self, ev: dict):
        icon = KIND_ICONS.get(ev["kind"], "\u2022")
        item = QListWidgetItem(f"{icon}  {fmt_ts(ev['ts'])}   {ev['message']}")
        item.setForeground(QColor(LEVEL_COLORS.get(ev["level"], theme.TEXT)))
        url = (ev.get("data") or {}).get("url", "")
        if url:
            item.setData(Qt.UserRole, url)
            item.setToolTip(url)
        self.log.addItem(item)
        if self.log.count() > 600:
            self.log.takeItem(0)

    def _log_double_click(self, item):
        url = item.data(Qt.UserRole)
        if url:
            self.request_open_url.emit(url)

    # ------------------------------------------------------------------ window behaviour
    def allow_quit(self):
        self._allow_quit = True

    def closeEvent(self, e):
        if not self._allow_quit and self.settings_mgr.get().minimize_to_tray:
            e.ignore()
            self.hide()
            self.closing_to_tray.emit()
        else:
            e.accept()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.WindowStateChange and self.isMinimized() \
                and self.settings_mgr.get().minimize_to_tray and not self._allow_quit:
            QTimer.singleShot(0, self.hide)
