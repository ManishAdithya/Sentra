"""Sentra's look: near-black graphite, one electric mint accent, bold display type.
State colours are reserved for status (you / checking / someone else), never decoration."""
from PySide6.QtGui import QColor, QFont, QFontDatabase

BG = "#08090C"
SURFACE = "#101217"
SURFACE_2 = "#161920"
SURFACE_3 = "#1D2129"
BORDER = "#242833"
TEXT = "#F2F4F7"
MUTED = "#8B93A3"
FAINT = "#5A6170"
ACCENT = "#2FF5B9"
ACCENT_DIM = "#1B8F6E"
WARN = "#FFB020"
DANGER = "#FF4D5E"
IDLE = "#6B7280"

STATE_COLORS = {
    "owner": ACCENT, "checking": WARN, "away": WARN, "stranger": DANGER,
    "locked": IDLE, "paused": IDLE, "off": IDLE,
    "challenge": WARN, "camera": DANGER, "locking": WARN, "lock_failed": DANGER, "fault": DANGER,
}
STATE_WORDS = {
    "owner": "YOU", "checking": "CHECKING", "away": "AWAY", "stranger": "SOMEONE ELSE",
    "locked": "LOCKED", "paused": "PAUSED", "off": "OFF",
    "challenge": "BLINK NOW", "camera": "NO CAMERA", "locking": "LOCKING", "lock_failed": "NOT LOCKED",
    "fault": "STOPPED",
}
STATE_LINES = {
    "owner": "You're at the screen. Sentra is watching your back.",
    "checking": "Someone is at the screen. Confirming it's you.",
    "away": "Nobody at the screen. Locking soon unless you're back.",
    "stranger": "That's not you. Locking now.",
    "locked": "Windows is locked. Unlock as usual and Sentra resumes.",
    "paused": "Guarding is paused. Your screen will not lock on its own.",
    "off": "Guarding is off. Start it to lock your PC when you leave.",
    "challenge": "Quick check that it's really you: blink as asked.",
    "camera": "Sentra can't see through the camera, so it can't protect you. Locking soon if it doesn't recover.",
    "locking": "Locking Windows and waiting for it to confirm.",
    "lock_failed": "Windows didn't lock. Sentra is covering the screen and trying again.",
    "fault": "Sentra's guard stopped working. Your screen is NOT protected right now.",
}
QUALITY_HINTS = {
    "dark": "Too dark to see your eyes", "bright": "Too much glare or backlight", "blur": "Picture is blurred",
    "flat": "Eyes not clear (glasses glare or low contrast)", "small": "Move a little closer",
}


def qc(hex_, alpha=255):
    c = QColor(hex_)
    c.setAlpha(alpha)
    return c


def _family(candidates):
    have = set(QFontDatabase.families())
    for f in candidates:
        if f in have:
            return f
    return "Segoe UI"


_DISPLAY = None
_BODY = None


def display_font(px, weight=QFont.Weight.Bold):
    global _DISPLAY
    _DISPLAY = _DISPLAY or _family(["Segoe UI Variable Display", "Segoe UI"])
    f = QFont(_DISPLAY)
    f.setPixelSize(px)
    f.setWeight(weight)
    return f


def body_font(px, weight=QFont.Weight.Normal):
    global _BODY
    _BODY = _BODY or _family(["Segoe UI Variable Text", "Segoe UI"])
    f = QFont(_BODY)
    f.setPixelSize(px)
    f.setWeight(weight)
    return f


def stylesheet():
    return f"""
    * {{ outline: none; }}
    QWidget {{ color: {TEXT}; }}
    #Root {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 14px; }}
    #Sidebar {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(18,21,27,235), stop:1 rgba(12,14,18,235)); border-top-left-radius: 14px; border-bottom-left-radius: 14px;
                border-right: 1px solid {BORDER}; }}
    #Card {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 14px; }}
    #CardRaised {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 14px; }}
    QLabel#Muted {{ color: {MUTED}; }}
    QLabel#Faint {{ color: {FAINT}; }}
    QLabel#Eyebrow {{ color: {ACCENT}; font-weight: 700; letter-spacing: 2px; font-size: 12px; }}
    QLabel#Error {{ color: {DANGER}; font-weight: 600; }}

    QPushButton {{ border: none; border-radius: 10px; padding: 0 18px; min-height: 42px; font-weight: 600; }}
    QPushButton#Primary {{ background: {ACCENT}; color: #04140F; font-weight: 700; }}
    QPushButton#Primary:hover {{ background: #5CF8C9; }}
    QPushButton#Primary:pressed {{ background: #22D9A2; }}
    QPushButton#Primary:disabled {{ background: {SURFACE_3}; color: {FAINT}; }}
    QPushButton#Secondary {{ background: {SURFACE_3}; color: {TEXT}; border: 1px solid {BORDER}; }}
    QPushButton#Secondary:hover {{ background: #252A34; border-color: #2F6B58; }}
    QPushButton#Danger {{ background: rgba(255,77,94,18); color: {DANGER}; border: 1px solid #5A2830; }}
    QPushButton#Danger:hover {{ background: #2A1418; border-color: {DANGER}; }}
    QPushButton#Ghost {{ background: transparent; color: {MUTED}; padding: 0 10px; }}
    QPushButton#Ghost:hover {{ color: {TEXT}; }}
    QPushButton#Nav {{ background: transparent; color: {MUTED}; text-align: left; padding-left: 16px;
                       min-height: 44px; font-weight: 600; border-radius: 10px; }}
    QPushButton#Nav:hover {{ background: {SURFACE_2}; color: {TEXT}; }}
    QPushButton#Nav:checked {{ background: transparent; color: {TEXT}; }}
    QPushButton#Nav:checked:hover {{ background: transparent; }}
    QPushButton#TitleBtn {{ background: transparent; color: {MUTED}; min-height: 32px; min-width: 40px;
                            padding: 0; border-radius: 8px; font-size: 15px; }}
    QPushButton#TitleBtn:hover {{ background: {SURFACE_3}; color: {TEXT}; }}
    QPushButton#TitleClose:hover {{ background: {DANGER}; color: white; }}

    QLineEdit {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 10px; padding: 0 14px;
                 min-height: 46px; font-size: 16px; selection-background-color: {ACCENT_DIM}; }}
    QLineEdit:focus {{ border-color: {ACCENT}; }}

    QSlider::groove:horizontal {{ height: 6px; background: {SURFACE_3}; border-radius: 3px; }}
    QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 3px; }}
    QSlider::handle:horizontal {{ background: {TEXT}; width: 18px; height: 18px; margin: -6px 0; border-radius: 9px; }}

    QComboBox {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 10px; padding: 0 12px; min-height: 40px; }}
    QComboBox QAbstractItemView {{ background: {SURFACE_2}; border: 1px solid {BORDER}; selection-background-color: {SURFACE_3}; }}

    QScrollArea {{ background: transparent; border: none; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px; }}
    QScrollBar::handle:vertical {{ background: {SURFACE_3}; border-radius: 3px; min-height: 30px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}

    QMenu {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 10px; padding: 6px; }}
    QMenu::item {{ padding: 8px 18px; border-radius: 6px; }}
    QMenu::item:selected {{ background: {SURFACE_3}; }}
    QMenu::item:disabled {{ color: {MUTED}; }}
    QMenu::separator {{ height: 1px; background: {BORDER}; margin: 6px 8px; }}
    QToolTip {{ background: {SURFACE_3}; color: {TEXT}; border: 1px solid {BORDER}; padding: 6px; }}
    """
