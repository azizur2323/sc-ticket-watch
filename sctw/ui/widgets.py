"""Small custom widgets: pulsing status dot, poster placeholder, switch, alert banner."""
from __future__ import annotations

import math
import os

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from . import theme


class StatusDot(QWidget):
    """Coloured dot that gently pulses while 'active'."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(16, 16)
        self._color = QColor(theme.MUTED)
        self._active = False
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(60)

    def set_state(self, color: str, active: bool):
        self._color = QColor(color)
        self._active = active
        self.update()

    def _tick(self):
        if self._active:
            self._phase = (self._phase + 0.12) % (2 * math.pi)
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor(self._color)
        if self._active:
            halo = QColor(c)
            halo.setAlpha(int(40 + 50 * (0.5 + 0.5 * math.sin(self._phase))))
            p.setBrush(halo)
            p.setPen(Qt.NoPen)
            p.drawEllipse(QRectF(0, 0, 16, 16))
        p.setBrush(c)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(4, 4, 8, 8))


class PosterWidget(QWidget):
    """Movie poster placeholder. Drop a file named poster.png in the data folder to use a real one."""

    def __init__(self, title: str, poster_path: str = "", parent=None):
        super().__init__(parent)
        self.title = title
        self.setFixedSize(150, 220)
        self._pix = QPixmap(poster_path) if poster_path and os.path.exists(poster_path) else None

    def set_title(self, t: str):
        self.title = t
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, self.width(), self.height()), 14, 14)
        p.setClipPath(path)
        if self._pix and not self._pix.isNull():
            p.drawPixmap(self.rect(), self._pix.scaled(self.size(), Qt.KeepAspectRatioByExpanding,
                                                       Qt.SmoothTransformation))
            return
        g = QLinearGradient(0, 0, self.width(), self.height())
        g.setColorAt(0, QColor("#2a2233"))
        g.setColorAt(1, QColor("#0f1118"))
        p.fillRect(self.rect(), QBrush(g))
        p.setPen(QPen(QColor(255, 176, 46, 90), 2))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(35, 40, 80, 80))
        p.setBrush(QColor(255, 176, 46, 200))
        p.setPen(Qt.NoPen)
        tri = QPainterPath()
        tri.moveTo(67, 65)
        tri.lineTo(67, 95)
        tri.lineTo(92, 80)
        tri.closeSubpath()
        p.drawPath(tri)
        f = QFont("Segoe UI", 11)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(10, 135, 130, 70), Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap, self.title)


class Pill(QLabel):
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignCenter)
        self.set_style(theme.MUTED)

    def set_style(self, color: str):
        c = QColor(color)
        self.setStyleSheet(
            f"background: rgba({c.red()},{c.green()},{c.blue()},0.16); color: {color};"
            f"border: 1px solid rgba({c.red()},{c.green()},{c.blue()},0.55); border-radius: 12px;"
            "padding: 5px 14px; font-weight: 700; letter-spacing: 1px; font-size: 12px;")


def card(parent=None) -> QFrame:
    f = QFrame(parent)
    f.setObjectName("card")
    return f


class AlertBanner(QFrame):
    """Prominent in-app notification that slides open when tickets are detected."""
    open_clicked = Signal(str)
    dismissed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("banner")
        self._url = ""
        self.setMaximumHeight(0)
        self.setMinimumHeight(0)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(20, 14, 16, 14)
        lay.setSpacing(14)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.title = QLabel("")
        self.title.setStyleSheet("font-size: 17px; font-weight: 700;")
        self.detail = QLabel("")
        self.detail.setObjectName("muted")
        self.detail.setWordWrap(True)
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        col.addWidget(self.title)
        col.addWidget(self.detail)
        lay.addLayout(col, 1)
        self.open_btn = QPushButton("Open Booking")
        self.open_btn.setObjectName("success")
        self.open_btn.setCursor(Qt.PointingHandCursor)
        self.open_btn.clicked.connect(lambda: self.open_clicked.emit(self._url))
        self.close_btn = QPushButton("Dismiss")
        self.close_btn.clicked.connect(self.hide_banner)
        lay.addWidget(self.open_btn)
        lay.addWidget(self.close_btn)
        self._anim = QPropertyAnimation(self, b"maximumHeight", self)
        self._anim.setDuration(380)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.pulse = QTimer(self)
        self.pulse.timeout.connect(self._pulse)
        self._p = 0

    def show_alert(self, title: str, detail: str, url: str, strong: bool):
        self._url = url
        self.title.setText(title)
        self.detail.setText(detail)
        self.setObjectName("banner" if strong else "bannerWarn")
        self.style().unpolish(self)
        self.style().polish(self)
        self.open_btn.setEnabled(bool(url))
        self._anim.stop()
        self._anim.setStartValue(self.maximumHeight())
        self._anim.setEndValue(120)
        self._anim.start()
        self.pulse.start(700)

    def hide_banner(self):
        self.pulse.stop()
        self._anim.stop()
        self._anim.setStartValue(self.maximumHeight())
        self._anim.setEndValue(0)
        self._anim.start()
        self.dismissed.emit()

    def _pulse(self):
        self._p ^= 1
        self.title.setStyleSheet("font-size: 17px; font-weight: 700; color: %s;" %
                                 (theme.GREEN if self._p else theme.TEXT))
