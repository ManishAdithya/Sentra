"""Custom-painted widgets: status orb, PIN field, eye-band camera view, toggle, score bar."""
import math
import time

import numpy as np
from PySide6.QtCore import (QEasingCurve, QPointF, QPropertyAnimation, QRectF, QSize, Qt, QTimer,
                            Signal, Property)
from PySide6.QtGui import (QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QPolygonF, QRadialGradient)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QAbstractButton, QFrame, QLabel, QSizePolicy, QWidget

from .. import paths
from . import theme as T


# ---------------------------------------------------------------- helpers
def label(text, font=None, name=None, wrap=False, color=None):
    w = QLabel(text)
    if font is not None:
        w.setFont(font)
    if name:
        w.setObjectName(name)
    if color:
        w.setStyleSheet(f"color: {color};")
    w.setWordWrap(wrap)
    return w


def card(raised=False):
    from .motion import GlowCard
    return GlowCard(raised)


def svg_pixmap(name, size, dpr=2.0):
    r = QSvgRenderer(paths.asset(name))
    vb = r.viewBoxF()
    w, h = (size, size * vb.height() / vb.width()) if vb.width() >= vb.height() else (size * vb.width() / vb.height(), size)
    pm = QPixmap(int(w * dpr), int(h * dpr))
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    r.render(p)
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def eye_band(pts, w, h):
    """Normalised 4-point periocular box from 478 landmarks (same geometry as the crop)."""
    from periocular.detect import eye_centers
    r, l = eye_centers(pts)
    iod = float(np.linalg.norm(l - r))
    ang = math.atan2(l[1] - r[1], l[0] - r[0])
    u = np.array([math.cos(ang), math.sin(ang)])
    v = np.array([-math.sin(ang), math.cos(ang)])
    c = (r + l) / 2 - 0.1 * iod * v
    box = [c + sx * 1.1 * iod * u + sy * 0.46 * iod * v for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    return (np.array(box) / [w, h]).tolist()


def bgr_to_qimage(bgr, mirror=True):
    import cv2
    img = cv2.flip(bgr, 1) if mirror else bgr
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    h, w = rgb.shape[:2]
    return QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()


# ---------------------------------------------------------------- status orb
class StatusOrb(QWidget):
    """Animated eye-orb: breathing glow, rotating scan arcs, state colour and a particle eye that
    blinks, looks around, scans while checking and narrows at a stranger."""

    def __init__(self, size=300):
        super().__init__()
        self.setFixedSize(size, size)
        self.state = "off"
        self.color = QColor(T.STATE_COLORS["off"])
        self._target = QColor(self.color)
        self.t0 = time.time()
        self.changed_at = 0.0
        self.born = time.time()
        self.eye = None
        self._open = 0.1
        self._blink_at = 0.0
        self._next_blink = time.time() + 2.0
        self.timer = QTimer(self, interval=28, timeout=self.update)
        self.timer.start()

    def showEvent(self, e):
        self.born = time.time()                              # replay the power-up when the page appears
        super().showEvent(e)

    def set_state(self, state):
        if state != self.state:
            self.changed_at = time.time()                    # a ring pulses out on every change
        self.state = state
        self._target = QColor(T.STATE_COLORS.get(state, T.IDLE))

    def paintEvent(self, _):
        # ease colour towards the target
        now_ = time.time()
        dt_ = min(0.1, now_ - getattr(self, "_last", now_))
        self._last = now_
        k = 1 - math.exp(-dt_ * 9)                           # time-based, so it settles at any frame rate
        c, t = getattr(self, "_rgb", None) or [self.color.redF(), self.color.greenF(), self.color.blueF()], self._target
        self._rgb = [c[0] + (t.redF() - c[0]) * k, c[1] + (t.greenF() - c[1]) * k, c[2] + (t.blueF() - c[2]) * k]
        self.color = QColor.fromRgbF(*self._rgb)
        col = self.color
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        cx = cy = w / 2
        now = time.time() - self.t0
        live = self.state not in ("off", "paused", "locked")
        breathe = (math.sin(now * (2.4 if self.state == "stranger" else 1.3)) + 1) / 2 if live else 0.3
        from .motion import out_back, out_cubic
        up = time.time() - self.born
        p.translate(cx, cy)                                   # power-up: the orb scales in
        sc = 0.6 + 0.4 * out_back(up / 0.7, 1.4)
        p.scale(sc, sc)
        p.translate(-cx, -cy)
        p.setOpacity(min(1.0, up / 0.35))
        wave = time.time() - self.changed_at
        if wave < 0.9:                                        # state-change shockwave
            k = out_cubic(wave / 0.9)
            p.setPen(QPen(T.qc(self._target.name(), int(200 * (1 - k))), 3 * (1 - k) + 0.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            rr = w * (0.27 + 0.22 * k)
            p.drawEllipse(QPointF(cx, cy), rr, rr)

        # glow
        g = QRadialGradient(QPointF(cx, cy), w / 2)
        g.setColorAt(0.0, T.qc(col.name(), int(70 + 60 * breathe) if live else 30))
        g.setColorAt(0.55, T.qc(col.name(), int(18 + 20 * breathe) if live else 8))
        g.setColorAt(1.0, T.qc(col.name(), 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawEllipse(QPointF(cx, cy), w / 2, w / 2)

        # outer hairline + tick ring
        R = w * 0.40
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(T.qc(col.name(), 60), 1.2))
        p.drawEllipse(QPointF(cx, cy), R, R)
        for i in range(72):
            a = math.radians(i * 5)
            long_ = i % 6 == 0
            r1, r2 = R + 6, R + (14 if long_ else 10)
            p.setPen(QPen(T.qc(col.name(), 150 if long_ else 55), 1.6 if long_ else 1))
            p.drawLine(QPointF(cx + r1 * math.cos(a), cy + r1 * math.sin(a)),
                       QPointF(cx + r2 * math.cos(a), cy + r2 * math.sin(a)))

        # rotating scan arcs
        rect = QRectF(cx - R + 14, cy - R + 14, 2 * R - 28, 2 * R - 28)
        speed = 90 if live else 12
        for i, span in enumerate((70, 40)):
            start = (now * speed * (1 if i == 0 else -1.4) + i * 160) % 360
            pen = QPen(T.qc(col.name(), 230 if i == 0 else 140), 4 if i == 0 else 2.5)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(rect, int(start * 16), int(span * 16))

        # core disc
        core = w * 0.27
        cg = QRadialGradient(QPointF(cx, cy - core * 0.3), core * 1.3)
        cg.setColorAt(0, QColor("#161A21"))
        cg.setColorAt(1, QColor("#08090C"))
        p.setPen(QPen(T.qc(col.name(), 120), 1.5))
        p.setBrush(cg)
        p.drawEllipse(QPointF(cx, cy), core, core)

        # the particle eye, behaving like the state it shows
        from .particles import ParticleEye, W as EW, H as EH
        if self.eye is None:
            self.eye = ParticleEye(density=0.5, hud=False, brow=False, seed=9)
        st = self.state
        tnow = time.time()
        if live and tnow > self._next_blink and st in ("owner", "checking"):
            self._blink_at, self._next_blink = tnow, tnow + 3.5 + (hash(int(tnow)) % 40) / 10
        b = (tnow - self._blink_at) / 0.3
        blink = math.sin(math.pi * b) if 0 < b < 1 else 0.0
        target_open = 0.1 if not live else 1.0
        self._open += (target_open - self._open) * min(1.0, dt_ * 6)
        if st == "away":
            look = (0.9 * math.sin(now * 0.7), 0.25 * math.sin(now * 1.1))
        elif st == "stranger":
            look = (0.25 * math.sin(now * 7), 0.08 * math.cos(now * 5))
        else:
            look = (0.35 * math.sin(now * 0.45), 0.1 * math.sin(now * 0.33))
        scan = None
        if st == "checking":
            s = (now % 1.4) / 1.4
            scan = EH * 1.2 - s * EH * 2.4
        pupil = 0.78 if st == "stranger" else 1.0 + 0.08 * breathe
        self.eye.render(p, cx, cy, core * 0.98 / EW, col, t=now, open_=self._open * (1 - 0.95 * blink), look=look,
                        pupil=pupil, scan=scan, alpha=1.0 if live else 0.55, yaw=0.1 * math.sin(now * 0.4),
                        size=2.1)
        p.end()


# ---------------------------------------------------------------- PIN field
class PinField(QWidget):
    """Focusable PIN entry drawn as a pill of dots. Enter submits; shakes on error."""
    submitted = Signal(str)
    changed = Signal(str)

    def __init__(self, max_len=12, min_slots=6):
        super().__init__()
        self.text, self.max_len, self.error = "", max_len, False
        self.min_slots = min_slots                            # empty slots shown: the minimum PIN length
        self._shake = 0.0
        self.typed = []                                       # when each dot appeared, for the pop
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedHeight(72)
        self.setMinimumWidth(320)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.anim = QPropertyAnimation(self, b"shake", self)
        self.blink = QTimer(self, interval=16, timeout=self.update)
        self.blink.start()

    def get_shake(self):
        return self._shake

    def set_shake(self, v):
        self._shake = v
        self.update()

    shake = Property(float, get_shake, set_shake)

    def clear(self):
        self.text, self.error = "", False
        self.typed = []
        self.update()

    def fail(self):
        self.error = True
        self.anim.stop()
        self.anim.setDuration(420)
        self.anim.setKeyValues([(0, 0), (0.15, -12), (0.35, 10), (0.55, -7), (0.75, 4), (1, 0)])
        self.anim.start()

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.text:
                self.submitted.emit(self.text)
            return
        if k == Qt.Key.Key_Backspace:
            self.text = self.text[:-1]
        elif k == Qt.Key.Key_Escape:
            self.text = ""
        elif e.text() and e.text().isprintable() and len(self.text) < self.max_len:
            self.text += e.text()
            self.typed = self.typed[:len(self.text) - 1] + [time.time()]
        else:
            return super().keyPressEvent(e)
        self.error = False
        self.changed.emit(self.text)
        self.update()

    def mousePressEvent(self, _):
        self.setFocus()

    def focusInEvent(self, e):
        self.update()
        super().focusInEvent(e)

    def focusOutEvent(self, e):
        self.update()
        super().focusOutEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(2 + self._shake, 2, -2 + self._shake, -2)
        border = T.DANGER if self.error else (T.ACCENT if self.hasFocus() else T.BORDER)
        if self.hasFocus() and not self.error:                # soft focus glow
            for i, a in ((6, 18), (3, 40)):
                p.setPen(QPen(T.qc(T.ACCENT, a), i))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setPen(QPen(QColor(border), 1.6))
        p.setBrush(QColor(T.SURFACE_2))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        n = len(self.text)
        slots = max(self.min_slots, n)
        gap, dot = 30, 14
        total = (slots - 1) * gap
        x0, cy = r.center().x() - total / 2, r.center().y()
        from .motion import out_back
        for i in range(slots):
            c = QPointF(x0 + i * gap, cy)
            if i < n:
                age = time.time() - self.typed[i] if i < len(self.typed) else 1.0
                k = out_back(age / 0.28, 2.6)
                if age < 0.45:                                # a mint ring flashes out of a new dot
                    q = age / 0.45
                    p.setPen(QPen(T.qc(T.ACCENT, int(200 * (1 - q))), 2))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawEllipse(c, dot / 2 + 10 * q, dot / 2 + 10 * q)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(T.DANGER if self.error else (T.ACCENT if age < 0.35 else T.TEXT)))
                p.drawEllipse(c, dot / 2 * k, dot / 2 * k)
            else:
                p.setPen(QPen(QColor(T.FAINT), 1.6))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(c, dot / 2 - 1, dot / 2 - 1)
        if self.hasFocus() and n < slots and int(time.time() * 1.9) % 2 == 0 and self.isActiveWindow():
            x = x0 + n * gap                                  # caret under the next empty slot
            pen = QPen(QColor(T.ACCENT), 2.5)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawLine(QPointF(x - 6, cy + dot), QPointF(x + 6, cy + dot))
        p.end()


# ---------------------------------------------------------------- camera view
class CameraView(QWidget):
    """Mirrored camera frame with everything dimmed except the eye band (the only part
    Sentra uses), scanner corner brackets, and an optional caption."""

    def __init__(self, min_size=QSize(560, 420)):
        super().__init__()
        self.setMinimumSize(min_size)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.image, self.band, self.accent = None, None, QColor(T.ACCENT)
        self.placeholder = "Camera starting..."

    def set_frame(self, qimage, band=None, color=None):
        """band: 4 normalised points in UNMIRRORED frame coordinates."""
        self.image, self.band = qimage, band
        if color:
            self.accent = QColor(color)
        self.update()

    def clear(self, text="Camera off"):
        self.image, self.band, self.placeholder = None, None, text
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(self.rect())
        clip = QPainterPath()
        clip.addRoundedRect(r, 14, 14)
        p.setClipPath(clip)
        p.fillRect(r, QColor("#050608"))
        if self.image is None:
            p.setPen(QColor(T.FAINT))
            p.setFont(T.body_font(15))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.placeholder)
        else:
            iw, ih = self.image.width(), self.image.height()
            s = max(r.width() / iw, r.height() / ih)              # cover
            dw, dh = iw * s, ih * s
            dx, dy = (r.width() - dw) / 2, (r.height() - dh) / 2
            target = QRectF(dx, dy, dw, dh)
            p.drawImage(target, self.image)
            p.fillRect(r, QColor(5, 6, 8, 165))                    # dim everything...
            if self.band:
                poly = QPolygonF([QPointF(dx + (1 - x) * dw, dy + y * dh) for x, y in self.band])
                band_path = QPainterPath()
                band_path.addPolygon(poly)
                band_path.closeSubpath()
                p.save()
                p.setClipPath(band_path, Qt.ClipOperation.IntersectClip)
                p.drawImage(target, self.image)                    # ...except the eye band
                p.restore()
                p.setClipPath(clip)
                glow = QPen(T.qc(self.accent.name(), 90), 8)
                glow.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                p.setPen(glow)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPolygon(poly)
                p.setPen(QPen(self.accent, 2))
                p.drawPolygon(poly)
        # scanner brackets
        p.setClipping(False)
        m, L = 18, 28
        pen = QPen(T.qc(T.TEXT, 140), 2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        for (x, y, sx, sy) in ((m, m, 1, 1), (r.width() - m, m, -1, 1), (m, r.height() - m, 1, -1),
                               (r.width() - m, r.height() - m, -1, -1)):
            p.drawLine(QPointF(x, y), QPointF(x + sx * L, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + sy * L))
        p.setPen(QPen(QColor(T.BORDER), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 14, 14)
        p.end()


# ---------------------------------------------------------------- toggle
class Toggle(QAbstractButton):
    def __init__(self, checked=False):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(50, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._knob = 1.0 if checked else 0.0
        self.anim = QPropertyAnimation(self, b"knob", self)
        self.anim.setDuration(160)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)

    def get_knob(self):
        return self._knob

    def set_knob(self, v):
        self._knob = v
        self.update()

    knob = Property(float, get_knob, set_knob)      # not "pos": that would shadow QWidget.pos()

    def _animate(self, on):
        self.anim.stop()
        self.anim.setStartValue(self._knob)
        self.anim.setEndValue(1.0 if on else 0.0)
        self.anim.start()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        on = QColor(T.ACCENT)
        off = QColor(T.SURFACE_3)
        k = self._knob
        bg = QColor(int(off.red() + (on.red() - off.red()) * k), int(off.green() + (on.green() - off.green()) * k),
                    int(off.blue() + (on.blue() - off.blue()) * k))
        p.setPen(QPen(QColor(T.BORDER), 1) if k < 0.5 else Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 6
        x = r.left() + 3 + (r.width() - d - 6) * k
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#04140F") if k > 0.5 else QColor(T.MUTED))
        p.drawEllipse(QRectF(x, r.top() + 3, d, d))
        p.end()

    def sizeHint(self):
        return QSize(50, 28)


# ---------------------------------------------------------------- score bar
class ScoreBar(QWidget):
    """Horizontal 0.5-1.0 match meter with stranger / owner threshold marks."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(34)
        self.value, self.stranger, self.owner = None, 0.66, 0.69
        self.color = QColor(T.ACCENT)

    def set(self, value, stranger, owner, color):
        from .motion import _tween
        self.stranger, self.owner, self.color = stranger, owner, QColor(color)
        if value is None or self.value is None:
            self.value = value
            self.update()
            return
        from .motion import stop
        stop(getattr(self, "_anim", None))
        self._anim = _tween(self, self.value, value, 450, self._step)

    def _step(self, v):
        self.value = v
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        lo, hi = 0.5, 0.9
        r = QRectF(0, 8, self.width(), 10)
        fx = lambda v: r.left() + (min(max(v, lo), hi) - lo) / (hi - lo) * r.width()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(T.SURFACE_3))
        p.drawRoundedRect(r, 5, 5)
        # zones
        p.setBrush(T.qc(T.DANGER, 50))
        p.drawRoundedRect(QRectF(r.left(), r.top(), fx(self.stranger) - r.left(), r.height()), 5, 5)
        p.setBrush(T.qc(T.ACCENT, 40))
        p.drawRoundedRect(QRectF(fx(self.owner), r.top(), r.right() - fx(self.owner), r.height()), 5, 5)
        if self.value is not None:
            grad = QLinearGradient(r.left(), 0, fx(self.value), 0)
            grad.setColorAt(0, T.qc(self.color.name(), 120))
            grad.setColorAt(1, self.color)
            p.setBrush(QBrush(grad))
            p.drawRoundedRect(QRectF(r.left(), r.top(), fx(self.value) - r.left(), r.height()), 5, 5)
            p.setBrush(T.qc(self.color.name(), 60))
            p.drawEllipse(QPointF(fx(self.value), r.center().y()), 12, 12)
            p.setBrush(QColor(T.TEXT))
            p.drawEllipse(QPointF(fx(self.value), r.center().y()), 7, 7)
        for v, txt, col in ((self.stranger, "someone else", T.DANGER), (self.owner, "you", T.ACCENT)):
            x = fx(v)
            p.setPen(QPen(QColor(col), 1.5))
            p.drawLine(QPointF(x, r.top() - 4), QPointF(x, r.bottom() + 4))
        p.setPen(QColor(T.FAINT))
        p.setFont(T.body_font(11))
        p.drawText(QRectF(r.left(), r.bottom() + 4, 200, 14), Qt.AlignmentFlag.AlignLeft, "someone else")
        p.drawText(QRectF(r.right() - 200, r.bottom() + 4, 200, 14), Qt.AlignmentFlag.AlignRight, "you")
        p.end()


class Dot(QWidget):
    """Small state-coloured dot, used in the sidebar footer and activity rows."""

    def __init__(self, color=T.IDLE, size=10):
        super().__init__()
        self.color = QColor(color)
        self.setFixedSize(size, size)

    def set_color(self, color):
        self.color = QColor(color)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self.color)
        p.drawEllipse(QRectF(self.rect()).adjusted(1, 1, -1, -1))
        p.end()


class HeadLabel(QWidget):
    """Multi-line display headline with tight line spacing (QLabel can't do negative leading)."""

    def __init__(self, lines, px, weight=None, color=T.TEXT, leading=1.02, accent_from=None):
        super().__init__()
        from PySide6.QtGui import QFont, QFontMetrics
        self.lines, self.color = lines, QColor(color)
        self.accent_from = len(lines) if accent_from is None else accent_from
        self._self_reveal = True                               # rises line by line on its own
        self.shown_at = 0.0
        self.anim = QTimer(self, interval=16, timeout=self._tick)
        self.font_ = T.display_font(px, weight or QFont.Weight.Black)
        fm = QFontMetrics(self.font_)
        self.step = int(px * leading)
        self.ascent = fm.ascent()
        width = max(fm.horizontalAdvance(l) for l in lines) + 8
        self.setFixedSize(width, self.step * (len(lines) - 1) + fm.height())

    def showEvent(self, e):
        self.shown_at = time.time()
        self.anim.start()
        super().showEvent(e)

    def _tick(self):
        self.update()
        if time.time() - self.shown_at > 0.15 + 0.11 * len(self.lines) + 0.8:
            self.anim.stop()

    def paintEvent(self, _):
        from .motion import out_cubic
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(self.font_)
        now = time.time() - self.shown_at
        for i, line in enumerate(self.lines):
            k = out_cubic((now - 0.12 - i * 0.11) / 0.7)
            if k <= 0:
                continue
            p.setOpacity(k)
            y = self.ascent + i * self.step + (1 - k) * self.step * 0.45
            if i >= self.accent_from:
                g = QLinearGradient(0, 0, self.width(), 0)
                g.setColorAt(0, QColor(T.ACCENT))
                g.setColorAt(0.6, QColor("#8BFFE0"))
                g.setColorAt(1, QColor(T.ACCENT))
                p.setPen(QPen(QBrush(g), 1))
            else:
                p.setPen(self.color)
            p.drawText(QPointF(0, y), line)
        p.end()


class BitGrid(QWidget):
    """A 32x32 grid of the kind of 1024-bit BioHash code Sentra stores (illustrative bits)."""

    def __init__(self, cell=9, seed=7):
        super().__init__()
        rng = np.random.default_rng(seed)
        self.bits = rng.integers(0, 2, (32, 32))
        self.cell = cell
        self.setFixedSize(32 * cell + 31 * 2, 32 * cell + 31 * 2)
        self.t0 = time.time()
        QTimer(self, interval=60, timeout=self.update).start()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setPen(Qt.PenStyle.NoPen)
        sweep = ((time.time() - self.t0) * 9) % 44 - 6            # scan line row
        on, off = QColor(T.ACCENT), QColor(T.SURFACE_3)
        for y in range(32):
            glow = max(0.0, 1 - abs(y - sweep) / 4)
            for x in range(32):
                c = QColor(on) if self.bits[y, x] else QColor(off)
                if self.bits[y, x]:
                    c.setAlpha(int(110 + 145 * glow))
                p.setBrush(c)
                p.drawRoundedRect(QRectF(x * (self.cell + 2), y * (self.cell + 2), self.cell, self.cell), 2, 2)
        p.end()
