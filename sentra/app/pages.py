"""Sentra's screens. Pages only lay out widgets and emit intents; window.py owns the logic."""
import datetime as dt
import json
import os
import time

from PySide6.QtCore import QRectF, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLineEdit,
                               QMenu, QPushButton, QScrollArea, QSlider, QVBoxLayout, QWidget)

from .. import paths
from . import theme as T
from .motion import CountLabel, Eyebrow, GlowCard, Intro, SheenButton, Title, reveal, reveal_items
from .widgets import (BitGrid, CameraView, Dot, HeadLabel, PinField, ScoreBar, StatusOrb, Toggle, card,
                      eye_band, label, svg_pixmap)

W = QFont.Weight


def button(text, kind="Primary", width=None):
    b = SheenButton(text) if kind in ("Primary", "Danger") else QPushButton(text)
    b.setObjectName(kind)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if width:
        b.setFixedWidth(width)
    return b


def vbox(*items, spacing=12, margins=(0, 0, 0, 0)):
    l = QVBoxLayout()
    l.setSpacing(spacing)
    l.setContentsMargins(*margins)
    for it in items:
        if it is None:
            l.addStretch(1)
        elif isinstance(it, int):
            l.addSpacing(it)
        elif isinstance(it, QWidget):
            l.addWidget(it)
        else:
            l.addLayout(it)
    return l


def hbox(*items, spacing=12, margins=(0, 0, 0, 0)):
    l = QHBoxLayout()
    l.setSpacing(spacing)
    l.setContentsMargins(*margins)
    for it in items:
        if it is None:
            l.addStretch(1)
        elif isinstance(it, int):
            l.addSpacing(it)
        elif isinstance(it, QWidget):
            l.addWidget(it)
        else:
            l.addLayout(it)
    return l


class Page(QWidget):
    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def on_show(self):
        pass

    def play_in(self):
        """Stagger this page's pieces into place (called by the window after a transition)."""
        reveal([w for w in reveal_items(self.layout()) if not getattr(w, "_self_reveal", False)], delay=40)


class BusyBar(QWidget):
    """Thin indeterminate progress sweep."""

    def __init__(self, width=260):
        super().__init__()
        self.setFixedSize(width, 4)
        self.t0 = time.time()
        QTimer(self, interval=16, timeout=self.update).start()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(T.SURFACE_3))
        p.drawRoundedRect(QRectF(self.rect()), 2, 2)
        k = ((time.time() - self.t0) * 0.7) % 1.0
        w = self.width() * 0.35
        x = -w + (self.width() + w) * k
        p.setBrush(QColor(T.ACCENT))
        p.drawRoundedRect(QRectF(max(0, x), 0, min(w, self.width() - x, x + w), 4), 2, 2)
        p.end()


class ProgressRing(QWidget):
    def __init__(self, size=120):
        super().__init__()
        self.setFixedSize(size, size)
        self.value, self.text, self.color = 0.0, "", QColor(T.ACCENT)

    def set(self, value, text, color=T.ACCENT):
        self.value, self.text, self.color = max(0.0, min(1.0, value)), text, QColor(color)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        p.setPen(QPen(QColor(T.SURFACE_3), 9))
        p.drawEllipse(r)
        pen = QPen(self.color, 9)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(r, 90 * 16, int(-self.value * 360 * 16))
        p.setPen(QColor(T.TEXT))
        p.setFont(T.display_font(int(self.height() * 0.24)))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.text)
        p.end()


# =================================================================== splash
class SplashPage(Page):
    """Launch screen: plays the intro while the recognition models load."""

    def __init__(self):
        super().__init__()
        self.intro = Intro()
        self.setLayout(vbox(self.intro))

    def play_in(self):
        pass

    def fail(self, msg):
        self.intro.fail(msg)


# =================================================================== welcome
class WelcomePage(Page):
    setup = Signal()
    existing = Signal()
    back = Signal()

    def __init__(self):
        super().__init__()
        eyebrow = Eyebrow("Identity-aware screen guard")
        head = HeadLabel(["Your screen.", "Guarded by", "your eyes."], 60, leading=1.04, accent_from=1)
        body = label("Sentra locks your PC the moment you walk away, or the moment someone "
                     "else sits down. It recognises the skin and shape around your eyes, so it still "
                     "works when you're wearing a mask. Everything stays on this computer.",
                     T.body_font(16), "Muted", wrap=True)
        body.setMaximumWidth(470)
        self.go = button("Set up Sentra", width=200)
        self.go.clicked.connect(self.setup)
        self.have = button("I'm already enrolled", "Ghost")
        self.have.clicked.connect(self.existing)
        self.back_btn = button("Back", "Secondary", 110)
        self.back_btn.clicked.connect(self.back)
        self.back_btn.hide()
        left = vbox(None, eyebrow, 6, head, 10, body, 26, hbox(self.back_btn, self.go, self.have, None), None,
                    spacing=8)
        self.orb = StatusOrb(380)
        self.orb.set_state("owner")
        self.setLayout(hbox(left, None, self.orb, margins=(64, 0, 56, 30)))

    def set_has_users(self, has, can_go_back=False):
        self.have.setVisible(has)
        self.back_btn.setVisible(can_go_back)


# =================================================================== create profile
class ProfilePage(Page):
    back = Signal()
    proceed = Signal(str, str)
    CREATE_SUB = ("Your PIN locks your eye template. Sentra stores a scrambled 1024-bit code, never "
                  "a photo, and the code is useless without the PIN.")

    def __init__(self):
        super().__init__()
        self.reset_user = None                 # set: "Forgot PIN", choosing a new PIN for this profile
        self.eyebrow = eyebrow = Eyebrow("Step 1 of 2")
        self.title = title = Title("Create your profile", 40)
        self.sub = sub = label(self.CREATE_SUB, T.body_font(15), "Muted", wrap=True)
        sub.setMaximumWidth(520)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Your name")
        self.name.setMaxLength(32)
        self.name.setFixedWidth(360)
        self.pin1, self.pin2 = PinField(), PinField()
        for f in (self.pin1, self.pin2):
            f.setFixedWidth(360)
        self.name.returnPressed.connect(self.pin1.setFocus)
        self.pin1.submitted.connect(lambda _: self.pin2.setFocus())
        self.pin2.submitted.connect(lambda _: self._go())
        self.error = label("", name="Error")
        back = button("Back", "Secondary", 110)
        back.clicked.connect(self.back)
        go = button("Continue", width=160)
        go.clicked.connect(self._go)
        form = vbox(label("NAME", T.body_font(12, W.Bold), "Faint"), self.name, 14,
                    label("PIN  (6+ CHARACTERS)", T.body_font(12, W.Bold), "Faint"), self.pin1, 14,
                    label("CONFIRM PIN", T.body_font(12, W.Bold), "Faint"), self.pin2, spacing=8)
        left = vbox(None, eyebrow, title, sub, 22, form, 10, self.error, 14, hbox(back, go, None), None, spacing=10)
        vis = card()
        vis.setLayout(vbox(label("WHAT SENTRA STORES", T.body_font(11, W.Bold), "Faint"), 6, BitGrid(8),
                           10, label("1024 bits. No photo, no face.", T.body_font(15, W.DemiBold)),
                           label("Change your PIN and the code changes completely, so a stolen copy "
                                 "can be revoked.", T.body_font(13), "Muted", wrap=True),
                           spacing=6, margins=(24, 22, 24, 24)))
        vis.setFixedWidth(374)
        self.setLayout(hbox(left, None, vbox(None, vis, None), margins=(64, 0, 56, 30)))

    def set_reset(self, user):
        """user: choose a new PIN for this enrolled profile (Forgot PIN). None: a new profile."""
        self.reset_user = user
        self.eyebrow.setText("Forgot PIN" if user else "Step 1 of 2")
        self.title.setText("Choose a new PIN" if user else "Create your profile")
        self.sub.setText("Windows confirmed it's you. Choose a new PIN, then look at the camera so Sentra can "
                         "learn your eyes again: your old eye template was locked with the old PIN and "
                         "can't be reused. Any extra look (glasses) goes too; you can add it again."
                         if user else self.CREATE_SUB)
        self.name.setReadOnly(bool(user))

    def on_show(self):
        if self.reset_user:
            self.name.setText(self.reset_user)
        else:
            self.name.clear()
        self.pin1.clear()
        self.pin2.clear()
        self.error.setText("")
        (self.pin1 if self.reset_user else self.name).setFocus()

    def show_error(self, msg, field=None):
        self.error.setText(msg)
        if isinstance(field, PinField):
            field.fail()

    def _go(self):
        name, a, b = self.name.text().strip(), self.pin1.text, self.pin2.text
        if not name:
            return self.show_error("Enter your name.")
        from ..security import pin_problem
        problem = pin_problem(a, name)
        if problem:
            return self.show_error(problem, self.pin1)
        if a != b:
            self.pin2.clear()
            return self.show_error("The PINs don't match.", self.pin2)
        self.proceed.emit(name, a)


# =================================================================== choose existing
class ExistingPage(Page):
    back = Signal()
    chosen = Signal(str)

    def __init__(self):
        super().__init__()
        self.list = QVBoxLayout()
        self.list.setSpacing(8)
        back = button("Back", "Secondary", 110)
        back.clicked.connect(self.back)
        self.eyebrow = Eyebrow("Welcome back")
        self.title = Title("Who's using this PC?", 40)
        self.sub = label("", T.body_font(15), "Muted", wrap=True)
        self.sub.setMaximumWidth(620)
        self.setLayout(vbox(None, self.eyebrow, self.title, self.sub, 18, self.list, 18, hbox(back, None), None,
                            spacing=10, margins=(64, 0, 64, 30)))
        self.set_mode(False)

    def set_mode(self, approve):
        """approve=True: someone wants to add a new profile, and an enrolled person must OK it."""
        self.eyebrow.setText("New profile" if approve else "Welcome back")
        self.title.setText("Who's approving this?" if approve else "Who's using this PC?")
        self.sub.setText("Sentra already has a profile on this PC. Before someone new is added, one of the "
                         "people below must confirm it's them with their PIN and their eyes."
                         if approve else "Pick your profile. You'll confirm it with your PIN and a blink.")

    def set_users(self, users):
        while self.list.count():
            w = self.list.takeAt(0).widget()
            if w:
                w.deleteLater()
        for name, enrolled in users:
            b = QPushButton(f"   {name}")
            b.setObjectName("Secondary")
            b.setFixedSize(420, 56)
            b.setFont(T.body_font(16, W.DemiBold))
            b.setStyleSheet("text-align: left;")
            b.setToolTip(f"Enrolled {enrolled}")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, n=name: self.chosen.emit(n))
            self.list.addWidget(b)


# =================================================================== PIN
class PinPage(Page):
    back = Signal()
    submitted = Signal(str)
    forgot = Signal()

    def __init__(self):
        super().__init__()
        self.eyebrow = Eyebrow("Start guarding")
        self.title = Title("Confirm it's you", 44)
        self.sub = label("", T.body_font(16), "Muted", wrap=True)
        self.pin = PinField()
        self.pin.setFixedWidth(380)
        self.pin.submitted.connect(self.submitted)
        self.error = label("", name="Error")
        self.back_btn = button("Cancel", "Secondary", 120)
        self.back_btn.clicked.connect(self.back)
        go = button("Continue", width=160)
        go.clicked.connect(lambda: self.pin.text and self.submitted.emit(self.pin.text))
        self.forgot_btn = button("Forgot PIN?", "Ghost")
        self.forgot_btn.clicked.connect(self.forgot)
        logo = label("")
        logo.setPixmap(svg_pixmap("logo.svg", 72))
        self.setLayout(vbox(None, logo, 18, self.eyebrow, self.title, self.sub, 26, self.pin, 6, self.error, 18,
                            hbox(self.back_btn, go, 12, self.forgot_btn, None), None, spacing=10,
                            margins=(64, 0, 64, 30)))

    def busy(self, on):
        """While the Windows sign-in check is open."""
        self.forgot_btn.setEnabled(not on)
        self.forgot_btn.setText("Waiting for Windows..." if on else "Forgot PIN?")

    def prepare(self, user, eyebrow="START GUARDING", can_forget=True):
        self.forgot_btn.setVisible(can_forget)
        self.busy(False)
        self.eyebrow.setText(eyebrow)
        self.sub.setText(f"Enter the PIN for {user}. Then look at the camera and blink when asked.")
        self.error.setText("")
        self.pin.clear()
        self.pin.setFocus()

    def fail(self, msg):
        self.error.setText(msg)
        self.pin.clear()
        self.pin.fail()
        self.pin.setFocus()


# =================================================================== yes / no question
class QuestionPage(Page):
    """A single question with two answers (e.g. 'Do you wear glasses?', 'Delete this profile?')."""
    yes = Signal()
    no = Signal()

    def __init__(self):
        super().__init__()
        self.eyebrow = Eyebrow("")
        self.title = Title("", 44)
        self.title.setWordWrap(True)
        self.sub = label("", T.body_font(16), "Muted", wrap=True)
        self.sub.setMaximumWidth(620)
        self.no_btn = button("No", "Secondary")
        self.no_btn.setMinimumWidth(160)
        self.no_btn.clicked.connect(self.no)
        self.yes_btn = button("Yes")
        self.yes_btn.setMinimumWidth(200)
        self.yes_btn.clicked.connect(self.yes)
        logo = label("")
        logo.setPixmap(svg_pixmap("logo.svg", 72))
        self.setLayout(vbox(None, logo, 18, self.eyebrow, self.title, self.sub, 26,
                            hbox(self.no_btn, self.yes_btn, None), None, spacing=10, margins=(64, 0, 64, 30)))

    def ask(self, eyebrow, title, sub, yes="Yes", no="No", danger=False):
        self.eyebrow.setText(eyebrow)
        self.eyebrow.set_color(T.DANGER if danger else T.ACCENT)
        self.title.setText(title)
        self.sub.setText(sub)
        self.yes_btn.setText(yes)
        self.no_btn.setText(no)
        self.yes_btn.setObjectName("Danger" if danger else "Primary")
        self.yes_btn.style().unpolish(self.yes_btn)
        self.yes_btn.style().polish(self.yes_btn)


# =================================================================== camera capture
class GazeDot(QWidget):
    """Full-screen eye-movement check: a dot jumps between random places and the eyes must follow
    it. Covers the screen the app is on (the one with the webcam, normally) so the eyes move far
    enough to measure. Esc or the Cancel button (top right) cancels."""

    def __init__(self, on_cancel):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint |
                         Qt.WindowType.Tool)
        self.on_cancel = on_cancel
        self.dot, self.left, self.ready = (0.5, 0.5), 1.0, False
        self.heading = "Follow the dot with your eyes. Keep your head still."
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def _cancel_rect(self):
        return QRectF(self.width() - 140, 24, 116, 40)

    def present(self, screen):
        if not self.isVisible():
            if screen is not None:
                self.setScreen(screen)
                self.setGeometry(screen.geometry())
            self.show()
            self.raise_()
            self.activateWindow()

    def set_dot(self, dot, left, ready=False):
        self.dot, self.left, self.ready = dot, left, ready
        self.update()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.hide()
            self.on_cancel()

    def mousePressEvent(self, e):
        if self._cancel_rect().contains(e.position()):
            self.hide()
            self.on_cancel()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect()
        p.fillRect(r, QColor(T.BG))
        p.setPen(QColor(T.TEXT))
        p.setFont(T.body_font(18, W.DemiBold))
        p.drawText(QRectF(0, 28, r.width(), 30), Qt.AlignmentFlag.AlignCenter, self.heading)
        p.setPen(QColor(T.MUTED))
        p.setFont(T.body_font(13))
        p.drawText(QRectF(0, 60, r.width(), 22), Qt.AlignmentFlag.AlignCenter,
                   "A recording can't know where it goes next.  Esc or Cancel stops.")
        bar = QRectF(r.width() * 0.3, r.height() - 36, r.width() * 0.4, 4)
        p.fillRect(bar, QColor(T.SURFACE_3))
        p.fillRect(QRectF(bar.left(), bar.top(), bar.width() * max(0.0, min(1.0, self.left)), 4), QColor(T.ACCENT))
        x, y = self.dot[0] * r.width(), self.dot[1] * r.height()
        p.setPen(Qt.PenStyle.NoPen)
        glow = QColor(T.ACCENT)
        glow.setAlpha(60)
        p.setBrush(glow)
        p.drawEllipse(QRectF(x - 30, y - 30, 60, 60))
        p.setBrush(QColor(T.ACCENT))
        p.drawEllipse(QRectF(x - 14, y - 14, 28, 28))
        p.setBrush(QColor(T.BG))
        p.drawEllipse(QRectF(x - 4, y - 4, 8, 8))
        c = self._cancel_rect()
        p.setPen(QColor(T.BORDER))
        p.setBrush(QColor(T.SURFACE_3))
        p.drawRoundedRect(c, 10, 10)
        p.setPen(QColor(T.TEXT))
        p.setFont(T.body_font(14, W.DemiBold))
        p.drawText(c, Qt.AlignmentFlag.AlignCenter, "Cancel")
        if self.ready:
            p.setPen(QColor(T.ACCENT))
            p.setFont(T.body_font(15, W.Bold))
            p.drawText(QRectF(x - 150, y + 36, 300, 24), Qt.AlignmentFlag.AlignCenter, "Get ready: look here")
        p.end()


class CapturePage(Page):
    cancel = Signal()
    retry = Signal()

    def __init__(self):
        super().__init__()
        self.cam = CameraView()
        self.eyebrow = Eyebrow("")
        self.title = Title("", 34)
        self.title.setWordWrap(True)
        self.instr = label("", T.body_font(16), "Muted", wrap=True)
        self.ring = ProgressRing(150)
        self.big = label("", T.display_font(84, W.Black))
        self.big.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.dots = QHBoxLayout()
        self.dots.setSpacing(10)
        self.dot_widgets = [Dot(T.SURFACE_3, 18) for _ in range(4)]
        for d in self.dot_widgets:
            self.dots.addWidget(d)
        self.dots.addStretch(1)
        self.timebar = ScoreTimeBar()
        self.hint = label("", T.body_font(14, W.DemiBold), color=T.WARN, wrap=True)
        self.cancel_btn = button("Cancel", "Secondary", 120)
        self.cancel_btn.clicked.connect(self.cancel)
        self.retry_btn = button("Try again", width=140)
        self.retry_btn.clicked.connect(self.retry)
        side = vbox(self.eyebrow, self.title, self.instr, 18, self.ring, self.big, self.dots, 6, self.timebar, 8,
                    self.hint, None, hbox(self.cancel_btn, self.retry_btn, None), spacing=10)
        side_w = QWidget()
        side_w.setLayout(side)
        side_w.setFixedWidth(330)
        self.setLayout(hbox(self.cam, 28, side_w, margins=(36, 8, 40, 34)))
        self.gaze_dot = GazeDot(self.cancel.emit)

    def start(self, mode, user):
        self.mode = mode
        self.gaze_dot.hide()
        self.eyebrow.set_color(T.ACCENT)
        self.cam.clear("Camera starting...")
        self.hint.setText("")
        self.retry_btn.hide()
        self.cancel_btn.setText("Cancel")
        if mode in ("enrol", "reset"):
            self.eyebrow.setText("FORGOT PIN · STEP 2 OF 2" if mode == "reset" else "STEP 2 OF 2")
            self.title.setText("Look at the camera")
            self.instr.setText("Hold still with your eyes open. Sentra captures 20 views of your eye "
                               "region. Glasses are fine.")
            self.ring.show()
            self.ring.set(0, "0%")
            self.big.hide()
            self._dots(False)
            self.timebar.hide()
        else:
            self.eyebrow.setText({"add_look": "STEP 1 OF 2 · LIVENESS CHECK", "approve": "APPROVE NEW PROFILE",
                                  "revoke": "DELETE PROFILE"}.get(mode, "LIVENESS CHECK"))
            self.title.setText("Blink when asked")
            self.instr.setText("A photo can't blink. Blink exactly the number of times shown, at a "
                               "normal pace.")
            self.ring.hide()
            self.big.show()
            self.big.setText("...")
            self._dots(False)
            self.timebar.show()
            self.timebar.set(1.0)

    def _dots(self, show, required=0, seen=0):
        for i, d in enumerate(self.dot_widgets):
            d.setVisible(show and i < required)
            d.set_color(T.ACCENT if i < seen else T.SURFACE_3)

    def update_frame(self, qimg, out):
        if out.get("phase") == "gaze" and out.get("dot"):
            g = out.get("gaze") or {}
            self.gaze_dot.present(self.window().screen() if self.window() else None)
            self.gaze_dot.set_dot(out["dot"], g.get("remaining", 0.0) / max(g.get("window", 1.0), 0.1),
                                  g.get("ready", False))
            self.title.setText("Follow the dot")
            self.hint.setText("")
            return
        self.gaze_dot.hide()
        band = out.get("box")
        self.cam.set_frame(qimg, band, T.ACCENT)
        if out.get("phase") == "compute":
            self.title.setText("Checking...")
            self.hint.setText("")
            if self.mode in ("enrol", "reset"):
                self.ring.set(1.0, "100%")
            return
        self.hint.setText(out.get("hint", "") if out.get("hint") != "No face detected" else
                          "Move into view of the camera")
        if self.mode == "add_look" and out.get("phase") in ("switch", "capture2"):
            self._second_step(out)
        elif self.mode in ("enrol", "reset"):
            pr = out.get("progress", 0.0)
            self.ring.set(pr, f"{int(pr * 100)}%")
        else:
            ch = out.get("challenge")
            if ch:
                n, seen = ch["required"], ch["seen"]
                self.big.setText(f"Blink <span style='color:{T.ACCENT}'>{n}x</span>")
                self._dots(True, n, seen)
                self.timebar.set(ch["remaining"] / max(ch["window"], 0.1))

    def _second_step(self, out):
        """'Add a look', after the check: time to change glasses, then capture the new look."""
        self.eyebrow.setText("STEP 2 OF 2 · NEW LOOK")
        self.big.hide()
        self._dots(False)
        if out["phase"] == "switch":
            self.title.setText("Glasses on, or off")
            self.instr.setText("Put your glasses on (or take them off). Stay in front of the camera: "
                               "Sentra keeps watching that it's still you.")
            self.timebar.show()
            self.timebar.set(out.get("switch_remaining", 0.0) / 6.0)
            self.ring.hide()
        else:
            self.title.setText("Look at the camera")
            self.instr.setText("Hold still with your eyes open while Sentra captures the new look.")
            self.timebar.hide()
            self.ring.show()
            pr = out.get("progress", 0.0)
            self.ring.set(pr, f"{int(pr * 100)}%")

    def show_result(self, ok, title, detail):
        self.gaze_dot.hide()
        self.title.setText(title)
        self.instr.setText(detail)
        self.hint.setText("")
        self.cam.clear("")
        self.big.hide()
        self.timebar.hide()
        self._dots(False)
        self.ring.show()
        self.ring.set(1.0, "OK" if ok else "!", T.ACCENT if ok else T.DANGER)
        self.eyebrow.set_color(T.ACCENT if ok else T.DANGER)
        self.eyebrow.setText("Done" if ok else "Try again")
        self.retry_btn.setVisible(not ok)
        self.cancel_btn.setText("Back")


class ScoreTimeBar(QWidget):
    """Countdown bar for the blink window."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(6)
        self.v = 1.0

    def set(self, v):
        self.v = max(0.0, min(1.0, v))
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(T.SURFACE_3))
        p.drawRoundedRect(QRectF(self.rect()), 3, 3)
        p.setBrush(QColor(T.WARN if self.v < 0.35 else T.ACCENT))
        p.drawRoundedRect(QRectF(0, 0, self.width() * self.v, self.height()), 3, 3)
        p.end()


# =================================================================== home / guard
class StatCard(GlowCard):
    def __init__(self, title, value="-", sub=""):
        super().__init__()
        self.t = label(title.upper(), T.body_font(11, W.Bold), "Faint")
        self.v = CountLabel(value, T.display_font(28, W.Black))
        self.s = label(sub, T.body_font(12), "Muted")
        self.s.setVisible(bool(sub))
        self.setLayout(vbox(self.t, self.v, self.s, spacing=2, margins=(18, 12, 18, 12)))

    def set(self, value, sub=None):
        if value.isdigit():
            self.v.roll(int(value))
        else:
            self.v.forget()
            self.v.setText(value)
        if sub is not None:
            self.s.setText(sub)
            self.s.setVisible(bool(sub))


class HomePage(Page):
    start_stop = Signal()
    lock_now = Signal()
    pause = Signal(int)
    resume = Signal()
    present = Signal(int)            # presentation mode for N seconds (0 = end it)

    def __init__(self):
        super().__init__()
        self.eyebrow = Eyebrow("Guard")
        self.title = Title("Guarding is off", 36)
        self.line = label(T.STATE_LINES["off"], T.body_font(15), "Muted")
        self.mode_badge = label("  TEST MODE  ", T.body_font(11, W.Bold))
        self.mode_badge.setStyleSheet(f"color: {T.WARN}; border: 1px solid {T.WARN}; border-radius: 6px; padding: 3px 4px;")
        self.present_badge = label("  PRESENTING  ", T.body_font(11, W.Bold))
        self.present_badge.setStyleSheet(f"color: {T.ACCENT}; border: 1px solid {T.ACCENT}; border-radius: 6px; padding: 3px 4px;")
        self.present_badge.setVisible(False)
        head = hbox(vbox(self.eyebrow, self.title, self.line, spacing=2), None, self.present_badge, self.mode_badge)

        # orb card
        self.orb = StatusOrb(270)
        self.word = label("OFF", T.display_font(20, W.Black))
        self.word.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.word.setStyleSheet(f"letter-spacing: 6px; color: {T.IDLE};")
        orb_card = self.orb_card = card()
        orb_card.setLayout(vbox(None, hbox(None, self.orb, None), self.word, None, spacing=4, margins=(16, 10, 16, 16)))
        orb_card.setFixedWidth(360)

        # match card
        self.score_val = CountLabel("--", T.display_font(42, W.Black))
        self.score_cap = label("Waiting for a face", T.body_font(13), "Muted")
        self.bar = ScoreBar()
        match = card()
        match.setLayout(vbox(label("MATCH", T.body_font(11, W.Bold), "Faint"),
                             hbox(self.score_val, None, self.score_cap), self.bar, spacing=4,
                             margins=(20, 14, 20, 12)))
        self.locks = StatCard("Locks today", "0", "")
        self.uptime = StatCard("Guarding for", "--", "")
        self.cam = CameraView(min_size=QSize(300, 120))
        cam_card = card()
        self.cam_toggle = Toggle(True)
        cam_card.setLayout(vbox(hbox(label("LIVE VIEW", T.body_font(11, W.Bold), "Faint"), None,
                                     label("eyes only", T.body_font(12), "Faint"), self.cam_toggle),
                                self.cam, spacing=8, margins=(16, 12, 16, 14)))
        right = vbox(match, hbox(self.locks, self.uptime), cam_card, spacing=14)

        # actions
        self.go = button("Start guarding", width=200)
        self.go.clicked.connect(self.start_stop)
        self.pause_btn = button("Pause", "Secondary", 120)
        menu = QMenu(self)
        menu.addAction("15 minutes", lambda: self.pause.emit(15 * 60))
        menu.addAction("1 hour", lambda: self.pause.emit(60 * 60))
        menu.addAction("Until I resume", lambda: self.pause.emit(24 * 3600))
        self.pause_btn.setMenu(menu)
        self.resume_btn = button("Resume", "Secondary", 120)
        self.resume_btn.clicked.connect(self.resume)
        self.lock_btn = button("Lock now", "Secondary", 130)
        self.lock_btn.clicked.connect(self.lock_now)
        self.present_btn = button("Presenting", "Secondary", 140)
        self.present_btn.setToolTip("Presentation mode: no privacy shield for a while (meetings, demos, "
                                    "screen sharing). Locking still works as usual.")
        pmenu = QMenu(self)
        pmenu.addAction("30 minutes", lambda: self.present.emit(30 * 60))
        pmenu.addAction("1 hour", lambda: self.present.emit(60 * 60))
        pmenu.addAction("End presentation mode", lambda: self.present.emit(0))
        self.present_btn.setMenu(pmenu)
        actions = hbox(self.go, self.pause_btn, self.resume_btn, self.lock_btn, self.present_btn, None)

        self.setLayout(vbox(head, hbox(orb_card, right, spacing=14), actions, spacing=14,
                            margins=(36, 0, 36, 26)))
        self.set_guarding(False, False)

    def set_guarding(self, on, dry_run):
        self.go.setText("Stop guarding" if on else "Start guarding")
        self.go.setObjectName("Danger" if on else "Primary")
        self.go.style().unpolish(self.go)
        self.go.style().polish(self.go)
        self.pause_btn.setEnabled(on)
        self.lock_btn.setEnabled(on)
        self.present_btn.setEnabled(on)
        self.mode_badge.setVisible(dry_run)
        if not on:
            self.set_state("off", None, None)
            self.cam.clear("Camera is off while Sentra isn't guarding")
            self.uptime.set("--", "")

    def set_presenting(self, minutes_left):
        on = minutes_left is not None
        self.present_badge.setVisible(on)
        if on:
            self.present_badge.setText(f"  PRESENTING · {max(1, minutes_left)} MIN  ")

    def set_state(self, state, score, cfg, info=None):
        color = T.STATE_COLORS.get(state, T.IDLE)
        self.orb.set_state(state)
        self.orb_card.set_tint(None if state == "off" else color)
        self.eyebrow.set_color(T.ACCENT if state in ("off", "owner") else color)
        self.word.setText(T.STATE_WORDS.get(state, state.upper()))
        self.word.setStyleSheet(f"letter-spacing: 6px; color: {color};")
        titles = {"off": "Guarding is off", "paused": "Paused", "locked": "Locked"}
        self.title.setText(titles.get(state, "Guarding"))
        info = info or {}
        line = T.STATE_LINES.get(state, "")
        if state == "camera" and info.get("detail"):
            line = info["detail"]
        elif info.get("remote") and state not in ("off", "paused", "locked"):
            line += "  Remote Desktop session: protection depends on the camera Windows can reach here."
        self.line.setText(line)
        self.pause_btn.setVisible(state != "paused")
        self.resume_btn.setVisible(state == "paused")
        if cfg is not None:
            self.bar.set(score, cfg.stranger_threshold, cfg.owner_threshold, color)
        if score is None or state in ("off", "locked", "paused"):
            self.score_val.forget()
            self.score_val.setText("--")
            self.score_val.setStyleSheet(f"color: {T.FAINT};")
            hint = T.QUALITY_HINTS.get(info.get("quality", ""), "")
            self.score_cap.setText({"away": "Nobody in view", "off": "Not guarding", "camera": "No camera picture"}
                                   .get(state, hint or "Waiting for a clear look"))
        else:
            self.score_val.roll(score, "{:.2f}", 450)
            self.score_val.setStyleSheet(f"color: {color};")
            self.score_cap.setText("That's you" if state == "owner" else
                                   "Doesn't match you" if state == "stranger" else "Checking")

    def set_preview(self, preview, color):
        if not self.cam_toggle.isChecked() or preview is None:
            if not self.cam_toggle.isChecked():
                self.cam.clear("Live view hidden")
            return
        from .widgets import bgr_to_qimage
        frame, face = preview
        h, w = frame.shape[:2]
        band = eye_band(face, w, h) if face is not None else None
        self.cam.set_frame(bgr_to_qimage(frame), band, color)


# =================================================================== activity
EVENT_STYLE = {
    "away": ("You walked away", T.WARN),
    "stranger": ("Someone else sat down", T.DANGER),
    "unverified": ("Couldn't confirm it was you", T.WARN),
    "manual": ("Locked from Sentra", T.IDLE),
    "camera": ("The camera stopped working", T.DANGER),
    "liveness": ("Blink check not passed", T.DANGER),
    "asleep": ("Eyes closed for a long time", T.WARN),
}


def describe(ev):
    e, time_ = ev.get("event"), ev.get("time", "")
    if e == "sentra_lock":
        what, col = EVENT_STYLE.get(ev.get("reason"), (ev.get("reason", "Locked"), T.IDLE))
        if ev.get("dry_run"):
            return f"Would lock: {what.lower()}", "Test mode, screen not locked", col, time_
        sc = ev.get("score")
        return f"Locked: {what.lower()}", (f"Match {sc:.2f}" if sc is not None else "No face in view"), col, time_
    if e == "sentra_lock_failed":
        what, _ = EVENT_STYLE.get(ev.get("reason"), (ev.get("reason", "Lock"), T.IDLE))
        return "Windows didn't lock", f"Tried {ev.get('attempts', 1)} time(s) after: {what.lower()}", T.DANGER, time_
    if e == "engine_fault":
        return "Guard stopped unexpectedly", ev.get("action", ""), T.DANGER, time_
    if e == "camera_restart":
        return "Camera restarted", "It stopped sending pictures", T.WARN, time_
    if e == "liveness_challenge":
        return "Blink check", f"Asked for {ev.get('required')} blinks", T.WARN, time_
    if e == "presentation":
        return ("Presentation mode on", f"{ev.get('minutes')} minutes, no privacy shield", T.ACCENT, time_)             if ev.get("on") else ("Presentation mode off", "", T.IDLE, time_)
    if e == "wake":
        return "PC woke up", "Confirming it's you again", T.IDLE, time_
    if e == "verify_throttled":
        return "Too many attempts", f"Next try allowed in {ev.get('wait_s')} s", T.DANGER, time_
    if e == "store_corrupt":
        return "Profile file was damaged", "It was set aside; enrol again to continue", T.DANGER, time_
    if e == "sentra_armed":
        return "Guarding started", f"Confirmed with match {ev.get('score', 0):.2f}" + (" (test mode)" if ev.get("dry_run") else ""), T.ACCENT, time_
    if e == "sentra_stopped":
        return "Guarding stopped", "", T.IDLE, time_
    if e == "pin_reset":
        return "PIN reset", f"Confirmed with Windows sign-in; eyes enrolled again (template v{ev.get('version', 1)})", T.WARN, time_
    if e == "pin_reset_failed":
        return "PIN reset refused", "Windows didn't confirm it was you", T.DANGER, time_
    if e == "swap_suspected":
        return "Different person suspected", "Eyes changed without the face leaving; confirming again", T.WARN, time_
    if e == "weak_match":
        return "Weak match at start", f"Match {ev.get('score', 0):.2f}: too dim to tell lookalikes apart", T.WARN, time_
    if e == "enrol":
        return "Profile created", f"Template v{ev.get('version', 1)} from {ev.get('frames', 0)} frames", T.ACCENT, time_
    if e == "verify" and not ev.get("accepted"):
        why = "blink check failed" if not ev.get("live") else "didn't match"
        return "Confirmation failed", f"{why}, match {ev.get('score', 0):.2f}", T.DANGER, time_
    return None


class ActivityPage(Page):
    def __init__(self):
        super().__init__()
        self.user = ""
        self.s_locks, self.s_strangers, self.s_away = StatCard("Locks today"), StatCard("Strangers caught"), StatCard("Walk-away locks")
        self.rows = QVBoxLayout()
        self.rows.setSpacing(0)
        inner = QWidget()
        inner.setLayout(vbox(self.rows, None, spacing=0))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(inner)
        scroll.viewport().setStyleSheet("background: transparent;")
        lst = card()
        lst.setLayout(vbox(scroll, margins=(6, 6, 6, 6)))
        self.setLayout(vbox(Eyebrow("Activity"), Title("What Sentra did", 40),
                            6, hbox(self.s_locks, self.s_strangers, self.s_away), lst, spacing=10,
                            margins=(36, 8, 36, 30)))

    def on_show(self):
        events = []
        if os.path.exists(paths.AUDIT):
            with open(paths.AUDIT) as f:
                for line in f:
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    if ev.get("user") == self.user:
                        events.append(ev)
        today = dt.date.today().strftime("%Y-%m-%d")
        real = [e for e in events if e.get("event") == "sentra_lock" and not e.get("dry_run")]
        self.s_locks.set(str(sum(e.get("time", "").startswith(today) for e in real)), "today")
        self.s_strangers.set(str(sum(e.get("reason") == "stranger" for e in real)), "all time")
        self.s_away.set(str(sum(e.get("reason") == "away" for e in real)), "all time")
        while self.rows.count():
            w = self.rows.takeAt(0).widget()
            if w:
                w.deleteLater()
        shown = 0
        for ev in reversed(events):
            d = describe(ev)
            if not d:
                continue
            title, detail, col, when = d
            self.rows.addWidget(ActivityRow(title, detail, col, when))
            shown += 1
            if shown >= 150:
                break
        if not shown:
            self.rows.addWidget(label("Nothing yet. Start guarding and Sentra's decisions show up here.",
                                      T.body_font(14), "Muted"))


class ActivityRow(QWidget):
    def __init__(self, title, detail, color, when):
        super().__init__()
        self.setFixedHeight(58)
        try:
            t = dt.datetime.strptime(when, "%Y-%m-%d %H:%M:%S")
            when = t.strftime("%H:%M") if t.date() == dt.date.today() else t.strftime("%d %b, %H:%M")
        except ValueError:
            pass
        self.setLayout(hbox(Dot(color, 12), 6, vbox(label(title, T.body_font(14, W.DemiBold)),
                                                     label(detail, T.body_font(12), "Muted"), spacing=1),
                            None, label(when, T.body_font(13), "Faint"), margins=(14, 6, 18, 6)))

    def paintEvent(self, e):
        p = QPainter(self)
        p.setPen(QPen(QColor(T.BORDER), 1))
        p.drawLine(14, self.height() - 1, self.width() - 14, self.height() - 1)
        p.end()


# =================================================================== settings
# (name, stranger_threshold, owner_threshold). Strict raises the "it's you" bar too: a close
# relative's eye region can score ~0.70-0.73, above the normal owner bar of 0.69, so moving only
# the stranger bar could never keep them out. Needs good light (the owner scores ~0.73-0.76 when dim).
SENSITIVITY = [("Relaxed", 0.63, 0.69), ("Balanced", 0.66, 0.69), ("Strict", 0.72, 0.76)]


class SettingsPage(Page):
    changed = Signal()
    switch_profile = Signal()
    add_look = Signal()
    delete_profile = Signal()

    def __init__(self):
        super().__init__()
        self.cfg = None
        self.profile = label("", T.body_font(15, W.DemiBold))
        self.profile_sub = label("", T.body_font(13), "Muted")
        sw = button("Use a different profile", "Secondary")
        sw.clicked.connect(self.switch_profile)
        self.look_btn = button("Add a look", "Secondary")
        self.look_btn.clicked.connect(self.add_look)
        self.look_sub = label("", T.body_font(13), "Muted", wrap=True)
        self.delete_btn = button("Delete profile", "Danger")
        self.delete_btn.clicked.connect(self.delete_profile)
        prof = self._section("PROFILE", [
            (vbox(self.profile, self.profile_sub, spacing=2), sw),
            (vbox(label("Glasses on and off", T.body_font(15, W.DemiBold)), self.look_sub, spacing=2),
             self.look_btn),
            (self._text("Delete this profile", "Removes your eye template and every look from this PC. "
                                               "You confirm it's you first, with your PIN and your eyes."),
             self.delete_btn),
        ])

        self.away = QSlider(Qt.Orientation.Horizontal)
        self.away.setRange(5, 60)
        self.away.setFixedWidth(260)
        self.away_lbl = label("", T.body_font(14, W.DemiBold))
        self.away_lbl.setFixedWidth(48)
        self.away.valueChanged.connect(self._away)
        self.sens = QButtonGroup(self)
        seg = QHBoxLayout()
        seg.setSpacing(0)
        for i, (name, *_) in enumerate(SENSITIVITY):
            b = QPushButton(name)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedSize(96, 38)
            r = "border-top-left-radius: 9px; border-bottom-left-radius: 9px;" if i == 0 else \
                "border-top-right-radius: 9px; border-bottom-right-radius: 9px;" if i == len(SENSITIVITY) - 1 else ""
            b.setStyleSheet(f"QPushButton {{ background: {T.SURFACE_2}; color: {T.MUTED}; border: 1px solid {T.BORDER};"
                            f" border-radius: 0; {r} min-height: 36px; padding: 0; }}"
                            f"QPushButton:checked {{ background: {T.SURFACE_3}; color: {T.TEXT}; border-color: #3A404D; }}")
            self.sens.addButton(b, i)
            seg.addWidget(b)
        self.sens.idClicked.connect(self._sens)
        self.onl = QButtonGroup(self)
        oseg = QHBoxLayout()
        oseg.setSpacing(0)
        for i, name in enumerate(("Relaxed", "Balanced", "Strict")):
            b = QPushButton(name)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedSize(96, 38)
            r = "border-top-left-radius: 9px; border-bottom-left-radius: 9px;" if i == 0 else                 "border-top-right-radius: 9px; border-bottom-right-radius: 9px;" if i == 2 else ""
            b.setStyleSheet(f"QPushButton {{ background: {T.SURFACE_2}; color: {T.MUTED}; border: 1px solid {T.BORDER};"
                            f" border-radius: 0; {r} min-height: 36px; padding: 0; }}"
                            f"QPushButton:checked {{ background: {T.SURFACE_3}; color: {T.TEXT}; border-color: #3A404D; }}")
            self.onl.addButton(b, i)
            oseg.addWidget(b)
        self.onl.idClicked.connect(lambda i: self._set("onlooker_sensitivity", i))
        lock = self._section("LOCKING", [
            (self._text("Lock after you leave", "How long the seat must be empty before Windows locks."),
             hbox(self.away, self.away_lbl, spacing=10)),
            (self._text("Stranger detection", "Balanced is tuned from real tests. Strict also needs a closer "
                                              "match to count as you, which keeps out lookalikes such as "
                                              "family members, but it needs good light or it may lock you."), seg),
        ])
        self.shield = Toggle()
        self.shield.toggled.connect(lambda v: self._set("shield_enabled", v))
        self.autostart = Toggle()
        self.autostart.toggled.connect(self._autostart)
        self.dry = Toggle()
        self.dry.toggled.connect(lambda v: self._set("dry_run", v))
        self.camera = QComboBox()
        for i in range(4):
            self.camera.addItem(f"Camera {i}", i)
        self.camera.setFixedWidth(160)
        self.camera.currentIndexChanged.connect(lambda j: self._set("camera", int(self.camera.itemData(j))))
        self.find_cams = button("Find cameras", "Secondary", 140)
        self.find_cams.clicked.connect(self._scan_cameras)
        self.liveness = Toggle()
        self.liveness.toggled.connect(lambda v: self._set("liveness_checks", v))
        self.gaze = Toggle()
        self.gaze.toggled.connect(lambda v: self._set("gaze_check", v))
        priv = self._section("PRIVACY & BEHAVIOUR", [
            (self._text("Privacy shield", "Cover the screen when someone looks over your shoulder."), self.shield),
            (self._text("Shoulder-surfing sensitivity", "How readily a second face counts as looking at your "
                                                        "screen. Strict reacts to people further away or "
                                                        "turned slightly aside."), oseg),
            (self._text("Blink checks", "If Sentra hasn't seen you blink for a while, it asks you to. "
                                        "Makes it much harder to fool with a photo."), self.liveness),
            (self._text("Eye-movement check", "Follow a moving dot for 6 seconds when you confirm it's you, "
                                              "and when you come back to the desk while guarding. Stops "
                                              "someone holding up a video of you."),
             self.gaze),
            (self._text("Start with Windows", "Open Sentra when you sign in, ready to confirm it's you."), self.autostart),
            (self._text("Test mode", "Log what would happen instead of locking. Good for trying it out."), self.dry),
            (self._text("Camera", "Takes effect the next time guarding starts."),
             hbox(self.find_cams, self.camera, spacing=10)),
        ])
        inner = QWidget()
        inner.setLayout(vbox(prof, lock, priv, None, spacing=14))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(inner)
        scroll.viewport().setStyleSheet("background: transparent;")
        self.setLayout(vbox(Eyebrow("Settings"), Title("Tune Sentra", 40),
                            6, scroll, spacing=10, margins=(36, 8, 36, 24)))

    def _text(self, title, sub):
        return vbox(label(title, T.body_font(15, W.DemiBold)), label(sub, T.body_font(13), "Muted", wrap=True), spacing=2)

    def _section(self, title, rows):
        c = card()
        lay = vbox(label(title, T.body_font(11, W.Bold), "Faint"), spacing=14, margins=(22, 18, 22, 20))
        for left, right in rows:
            row = QHBoxLayout()
            row.addLayout(left, 1)
            row.addSpacing(24)
            if isinstance(right, QWidget):
                row.addWidget(right, 0, Qt.AlignmentFlag.AlignVCenter)
            else:
                row.addLayout(right)
            lay.addLayout(row)
        c.setLayout(lay)
        return c

    def load(self, cfg, enrolled_on, autostart_on, looks=0):
        self.cfg = None                                       # don't save while populating
        from periocular.system import MAX_LOOKS
        self.look_sub.setText(
            "Wear glasses only some of the time? Add a second look so Sentra knows you both ways. "
            "You confirm it's you first, then put them on or take them off." if not looks else
            f"{1 + looks} looks enrolled. Revoking your profile removes them all.")
        self.look_btn.setEnabled(looks < MAX_LOOKS)
        self.profile.setText(cfg.user or "No profile")
        self.profile_sub.setText(f"Enrolled {enrolled_on}" if enrolled_on else "")
        self.away.setValue(int(cfg.away_s))
        self.away_lbl.setText(f"{int(cfg.away_s)} s")
        idx = min(range(len(SENSITIVITY)), key=lambda i: abs(SENSITIVITY[i][1] - cfg.stranger_threshold)
                  + abs(SENSITIVITY[i][2] - cfg.owner_threshold))
        self.sens.button(idx).setChecked(True)
        self.shield.setChecked(cfg.shield_enabled)
        self.dry.setChecked(cfg.dry_run)
        self.liveness.setChecked(cfg.liveness_checks)
        self.gaze.setChecked(cfg.gaze_check)
        self.onl.button(int(cfg.onlooker_sensitivity)).setChecked(True)
        j = self.camera.findData(cfg.camera)
        if j < 0:
            self.camera.addItem(f"Camera {cfg.camera}", cfg.camera)
            j = self.camera.count() - 1
        self.camera.setCurrentIndex(j)
        self.autostart.blockSignals(True)
        self.autostart.setChecked(autostart_on)
        self.autostart.blockSignals(False)
        for t in (self.shield, self.dry, self.autostart, self.liveness, self.gaze):
            t.set_knob(1.0 if t.isChecked() else 0.0)
        self.cfg = cfg

    def _set(self, key, value):
        if self.cfg is None:
            return
        setattr(self.cfg, key, value)
        self.cfg.save()
        self.changed.emit()

    def _away(self, v):
        self.away_lbl.setText(f"{v} s")
        self._set("away_s", float(v))

    def _sens(self, i):
        if self.cfg is None:
            return
        _, stranger, owner = SENSITIVITY[i]
        self.cfg.owner_threshold = owner                      # saved together with the stranger bar
        self._set("stranger_threshold", stranger)

    def _scan_cameras(self):
        """List the cameras that actually open. Runs off the UI thread; not while guarding,
        so it never fights the guard for the camera."""
        if getattr(self, "guarding", False):
            self.find_cams.setText("Stop guarding first")
            return
        from .workers import CameraScan
        self.find_cams.setEnabled(False)
        self.find_cams.setText("Looking...")
        self._scan = CameraScan()
        self._scan.found.connect(self._cameras_found)
        self._scan.start()

    def _cameras_found(self, found):
        self.find_cams.setEnabled(True)
        self.find_cams.setText("Find cameras")
        cur = self.cfg.camera if self.cfg else 0
        cfg, self.cfg = self.cfg, None
        self.camera.clear()
        idx = sorted(set(found) | {cur})
        for i in idx:
            self.camera.addItem(f"Camera {i}" + ("" if i in found else " (not found)"), i)
        self.camera.setCurrentIndex(idx.index(cur))
        self.cfg = cfg

    def _autostart(self, on):
        from .. import autostart
        if self.cfg is not None:
            autostart.set_enabled(on)
