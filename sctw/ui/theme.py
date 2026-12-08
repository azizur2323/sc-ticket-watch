"""Dark theme colours and the Qt style sheet."""
BG = "#0d0d10"
SURFACE = "#16161b"
SURFACE_2 = "#1d1d24"
BORDER = "#2a2a33"
TEXT = "#ececf1"
MUTED = "#8b8b99"
ACCENT = "#ffb02e"        # amber
GREEN = "#3ddc97"
RED = "#ff5c6c"
BLUE = "#6ea8ff"

QSS = f"""
* {{ font-family: "Segoe UI", "Inter", sans-serif; color: {TEXT}; font-size: 13px; }}
QMainWindow, QDialog, QWidget#root {{ background: {BG}; }}
QLabel {{ background: transparent; }}
QLabel#appname {{ font-size: 20px; font-weight: 600; letter-spacing: 0.5px; }}
QLabel#movietitle {{ font-size: 24px; font-weight: 700; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#sectiontitle {{ color: {MUTED}; font-size: 11px; font-weight: 600; letter-spacing: 1.4px; }}
QLabel#statvalue {{ font-size: 13px; font-weight: 600; }}
QFrame#card {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 16px; }}
QFrame#banner {{ background: #123524; border: 1px solid {GREEN}; border-radius: 14px; }}
QFrame#bannerWarn {{ background: #3a2a0b; border: 1px solid {ACCENT}; border-radius: 14px; }}
QFrame#errbar {{ background: #3a1218; border: 1px solid {RED}; border-radius: 12px; }}
QPushButton {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 12px;
              padding: 10px 18px; font-weight: 600; }}
QPushButton:hover {{ background: #26262f; border-color: #3a3a46; }}
QPushButton:pressed {{ background: #1a1a20; }}
QPushButton:disabled {{ color: #55555f; background: #131317; }}
QPushButton#primary {{ background: {ACCENT}; color: #14110a; border: none; }}
QPushButton#primary:hover {{ background: #ffc255; }}
QPushButton#primary:disabled {{ background: #4a3a1a; color: #8a7a55; }}
QPushButton#success {{ background: {GREEN}; color: #06150e; border: none; font-size: 14px; }}
QPushButton#success:hover {{ background: #5eeaaa; }}
QToolButton {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 12px; padding: 8px 11px;
              font-size: 15px; }}
QToolButton:hover {{ background: #26262f; }}
QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget::item {{ padding: 7px 8px; border-radius: 8px; margin: 1px 0; }}
QListWidget::item:hover {{ background: {SURFACE_2}; }}
QListWidget::item:selected {{ background: {SURFACE_2}; }}
QComboBox, QSpinBox, QLineEdit, QPlainTextEdit, QDateTimeEdit {{ background: {SURFACE_2}; border: 1px solid {BORDER};
              border-radius: 10px; padding: 7px 10px; selection-background-color: {ACCENT}; selection-color: #000; }}
QComboBox QAbstractItemView {{ background: {SURFACE_2}; border: 1px solid {BORDER}; selection-background-color: #33333f; }}
QCheckBox {{ spacing: 10px; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 5px; border: 1px solid #3a3a46; background: {SURFACE_2}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #33333f; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; padding: 9px 16px; color: {MUTED}; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QToolTip {{ background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER}; padding: 5px; }}
QMenu {{ background: {SURFACE}; border: 1px solid {BORDER}; padding: 6px; border-radius: 10px; }}
QMenu::item {{ padding: 7px 22px; border-radius: 6px; }}
QMenu::item:selected {{ background: {SURFACE_2}; }}
"""
