"""Sentra's motion and depth: the backdrop glow, glowing cards, sheen buttons, pill eyebrows,
animated numbers, staggered page reveals, page transitions and the launch intro.

Everything here is painted with QPainter and driven by short timers that stop when idle."""
import math
import time

from PySide6.QtCore import (QEasingCurve, QPoint, QPointF, QRectF, QTimer, Qt, QVariantAnimation, Signal)
from PySide6.QtGui import (QColor, QCursor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QRadialGradient)
from PySide6.QtWidgets import (QFrame, QGraphicsEffect, QLabel, QLayout, QPushButton, QWidget)

from . import theme as T

W = QFont.Weight


# ---------------------------------------------------------------- easing helpers
def clamp(x, lo=0.0, hi=1.0):
    return lo if x < lo else hi if x > hi else x


def out_cubic(t):
    t = clamp(t)
    return 1 - (1 - t) ** 3


def out_back(t, s=1.9):
    t = clamp(t) - 1
    return 1 + t * t * ((s + 1) * t + s)


def in_out(t):
    t = clamp(t)
    return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def mix(a, b, k):
    a, b = QColor(a), QColor(b)
    return QColor(int(a.red() + (b.red() - a.red()) * k), int(a.green() + (b.green() - a.green()) * k),
                  int(a.blue() + (b.blue() - a.blue()) * k), int(a.alpha() + (b.alpha() - a.alpha()) * k))


def stop(anim):
    """Stop an animation that may already have finished and been deleted."""
    try:
        if anim is not None:
            anim.stop()
    except RuntimeError:
        pass


def _tween(owner, start, end, ms, on_value, curve=QEasingCurve.Type.OutCubic, on_done=None):
    a = QVariantAnimation(owner)
    a.setStartValue(float(start))
    a.setEndValue(float(end))
    a.setDuration(ms)
    a.setEasingCurve(curve)
    a.valueChanged.connect(on_value)
    if on_done:
        a.finished.connect(on_done)
    a.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)
    return a


# ---------------------------------------------------------------- backdrop
class Backdrop(QFrame):
    """The window body: near-black, a soft state-coloured glow from the top and a faint grid
    that fades out from the centre (the website hero, in the app)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tint = QColor(T.ACCENT)
        self._from = QColor(self.tint)
        self._to = QColor(self.tint)
        self._grid = None

    def set_tint(self, color):
        color = QColor(color)
        if color == self._to:
            return
        self._from, self._to = QColor(self.tint), color
        _tween(self, 0, 1, 650, self._step)

    def _step(self, k):
        self.tint = mix(self._from, self._to, k)
        self.update()

    def _grid_pixmap(self):
        if self._grid is not None and self._grid.size() == self.size():
            return self._grid
        pm = QPixmap(self.size())
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setPen(QPen(QColor(255, 255, 255, 12), 1))
        step = 44
        for x in range(0, self.width(), step):
            p.drawLine(x, 0, x, self.height())
        for y in range(0, self.height(), step):
            p.drawLine(0, y, self.width(), y)
        # fade the grid out away from the upper middle
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        g = QRadialGradient(QPointF(self.width() * 0.62, self.height() * 0.18), self.width() * 0.55)
        g.setColorAt(0, QColor(0, 0, 0, 255))
        g.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(pm.rect(), g)
        p.end()
        self._grid = pm
        return pm

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, 14, 14)
        p.setClipPath(path)
        p.fillRect(r, QColor(T.BG))
        g = QRadialGradient(QPointF(r.width() * 0.62, -r.height() * 0.12), r.width() * 0.62)
        g.setColorAt(0, T.qc(self.tint.name(), 46))
        g.setColorAt(0.5, T.qc(self.tint.name(), 14))
        g.setColorAt(1, T.qc(self.tint.name(), 0))
        p.fillRect(r, g)
        g2 = QRadialGradient(QPointF(r.width() * 0.05, r.height() * 1.05), r.width() * 0.4)
        g2.setColorAt(0, T.qc(T.ACCENT, 14))
        g2.setColorAt(1, T.qc(T.ACCENT, 0))
        p.fillRect(r, g2)
        p.drawPixmap(0, 0, self._grid_pixmap())
        p.setClipping(False)
        p.setPen(QPen(QColor(T.BORDER), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, 14, 14)
        p.end()


# ---------------------------------------------------------------- glow card
class GlowCard(QFrame):
    """A card with depth: a soft top-lit gradient, a hairline highlight, an optional state tint
    and a mint spotlight that follows the pointer (like the website's feature cards)."""

    def __init__(self, raised=False):
        super().__init__()
        self.setObjectName("GlowCard")
        self.raised = raised
        self.tint = None
        self._hover = 0.0
        self._mouse = QPointF(-999, -999)
        self._poll = QTimer(self, interval=30, timeout=self._track)

    def set_tint(self, color):
        self.tint = QColor(color) if color else None
        self.update()

    def enterEvent(self, e):
        self._poll.start()
        _tween(self, self._hover, 1, 220, self._set_hover)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._poll.stop()
        _tween(self, self._hover, 0, 320, self._set_hover)
        super().leaveEvent(e)

    def _set_hover(self, v):
        self._hover = v
        self.update()

    def _track(self):
        m = QPointF(self.mapFromGlobal(QCursor.pos()))
        if (m - self._mouse).manhattanLength() > 1:
            self._mouse = m
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        rad = 16
        path = QPainterPath()
        path.addRoundedRect(r, rad, rad)
        g = QLinearGradient(0, 0, 0, r.height())
        g.setColorAt(0, QColor("#171A21" if self.raised else "#13161C"))
        g.setColorAt(1, QColor("#111318" if self.raised else "#0D0F13"))
        p.fillPath(path, g)
        p.save()
        p.setClipPath(path)
        if self.tint is not None:
            tg = QRadialGradient(QPointF(r.center().x(), r.bottom() + r.height() * 0.1), r.height() * 0.9)
            tg.setColorAt(0, T.qc(self.tint.name(), 40))
            tg.setColorAt(1, T.qc(self.tint.name(), 0))
            p.fillRect(r, tg)
        if self._hover > 0.01:
            sg = QRadialGradient(self._mouse, 260)
            sg.setColorAt(0, T.qc(T.ACCENT, int(26 * self._hover)))
            sg.setColorAt(1, T.qc(T.ACCENT, 0))
            p.fillRect(r, sg)
        # top hairline highlight
        hl = QLinearGradient(r.left(), 0, r.right(), 0)
        hl.setColorAt(0, QColor(255, 255, 255, 0))
        hl.setColorAt(0.5, QColor(255, 255, 255, 26))
        hl.setColorAt(1, QColor(255, 255, 255, 0))
        p.setPen(QPen(hl, 1))
        p.drawLine(QPointF(r.left() + rad, r.top() + 1), QPointF(r.right() - rad, r.top() + 1))
        p.restore()
        border = mix(T.BORDER, "#2F6B58", self._hover * 0.8)
        p.setPen(QPen(border, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()


# ---------------------------------------------------------------- primary button
class SheenButton(QPushButton):
    """Mint primary button: lifts on hover and a light sheen sweeps across it, like the site's CTA.
    When its object name is not "Primary" (e.g. switched to "Danger") it paints as a normal QSS button."""

    def __init__(self, text):
        super().__init__(text)
        self._sheen = -1.0
        self._hover = 0.0
        self._press = 0.0

    def enterEvent(self, e):
        if self.isEnabled():
            _tween(self, -0.4, 1.4, 750, self._set_sheen, QEasingCurve.Type.InOutCubic)
            _tween(self, self._hover, 1, 180, self._set_hover)
        super().enterEvent(e)

    def leaveEvent(self, e):
        _tween(self, self._hover, 0, 240, self._set_hover)
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        self._press = 1.0
        self.update()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        self._press = 0.0
        self.update()
        super().mouseReleaseEvent(e)

    def _set_sheen(self, v):
        self._sheen = v
        self.update()

    def _set_hover(self, v):
        self._hover = v
        self.update()

    def paintEvent(self, e):
        if self.objectName() != "Primary":
            return super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self._press:
            r = r.adjusted(1.5, 1.5, -1.5, -1.5)
        path = QPainterPath()
        path.addRoundedRect(r, 11, 11)
        if not self.isEnabled():
            p.fillPath(path, QColor(T.SURFACE_3))
            p.setPen(QColor(T.FAINT))
        else:
            g = QLinearGradient(0, r.top(), 0, r.bottom())
            g.setColorAt(0, mix("#5CF8C9", "#8BFFE0", self._hover))
            g.setColorAt(1, mix(T.ACCENT, "#5CF8C9", self._hover))
            p.fillPath(path, g)
            if -0.4 < self._sheen < 1.4:
                p.save()
                p.setClipPath(path)
                x = r.left() + r.width() * self._sheen
                sg = QLinearGradient(x - 60, 0, x + 60, 0)
                sg.setColorAt(0, QColor(255, 255, 255, 0))
                sg.setColorAt(0.5, QColor(255, 255, 255, 150))
                sg.setColorAt(1, QColor(255, 255, 255, 0))
                p.fillRect(r, sg)
                p.restore()
            p.setPen(QColor("#04140F"))
        f = QFont(self.font())
        f.setWeight(W.Bold)
        p.setFont(f)
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.text())
        p.end()


# ---------------------------------------------------------------- eyebrow pill
class Eyebrow(QWidget):
    """Mint pill with a pulsing dot and spaced caps, as on the website hero."""

    def __init__(self, text=""):
        super().__init__()
        self.font_ = T.body_font(11, W.Bold)
        self.font_.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.2)
        self.t0 = time.time()
        self.text_ = ""
        self.color = QColor(T.ACCENT)
        QTimer(self, interval=40, timeout=self.update).start()
        self.setText(text)

    def setText(self, text):
        self.text_ = text.upper()
        fm = QFontMetrics(self.font_)
        self.setFixedSize(fm.horizontalAdvance(self.text_) + 52, 28)
        self.update()

    def text(self):
        return self.text_

    def set_color(self, color):
        self.color = QColor(color)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        c = self.color.name()
        p.setPen(QPen(T.qc(c, 70), 1))
        p.setBrush(T.qc(c, 18))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        cx, cy = 18, r.center().y()
        k = ((time.time() - self.t0) / 2.0) % 1.0
        if k < 0.8:
            q = k / 0.8
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(c, int(150 * (1 - q))))
            p.drawEllipse(QPointF(cx, cy), 4 + 6 * q, 4 + 6 * q)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c))
        p.drawEllipse(QPointF(cx, cy), 4, 4)
        p.setFont(self.font_)
        p.setPen(QColor(c))
        p.drawText(r.adjusted(32, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text_)
        p.end()


# ---------------------------------------------------------------- titles and numbers
class Title(QLabel):
    """Display heading that ends in a mint full stop, the website's headline signature."""

    def __init__(self, text, px=40):
        super().__init__()
        self.setFont(T.display_font(px, W.Black))
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setText(text)

    def setText(self, text):
        body = text[:-1] if text.endswith(".") else text
        if body.endswith(("?", "!")):
            super().setText(f"{body[:-1]}<span style='color:{T.ACCENT}'>{body[-1]}</span>")
        else:
            super().setText(f"{body}<span style='color:{T.ACCENT}'>.</span>")


class CountLabel(QLabel):
    """A label whose number rolls to its new value instead of jumping."""

    def __init__(self, text="", font=None):
        super().__init__(text)
        if font is not None:
            self.setFont(font)
        self._v = None
        self._anim = None
        self.fmt = "{:.0f}"

    def roll(self, value, fmt="{:.0f}", ms=600):
        self.fmt = fmt
        if self._v is None or not self.isVisible():
            self._v = value
            self.setText(fmt.format(value))
            return
        stop(self._anim)
        start, self._v = self._v, value
        self._anim = _tween(self, start, value, ms, lambda v: self.setText(self.fmt.format(v)))

    def forget(self):
        self._v = None


# ---------------------------------------------------------------- staggered reveal
class _Rise(QGraphicsEffect):
    """Draws a widget faded and shifted down; animated to rest by reveal()."""

    def __init__(self, dy=22):
        super().__init__()
        self.k = 0.0
        self.dy = dy

    def boundingRectFor(self, r):
        return r.adjusted(0, 0, 0, self.dy)

    def draw(self, p):
        if self.k <= 0.001:
            return
        e = out_cubic(self.k)
        p.save()
        p.setOpacity(p.opacity() * min(1.0, self.k * 1.4))
        p.translate(0, (1 - e) * self.dy)
        self.drawSource(p)
        p.restore()


def reveal_items(layout, out=None, depth=0):
    """The widgets a page reveals one after another, in reading order."""
    out = [] if out is None else out
    if layout is None or depth > 3:
        return out
    for i in range(layout.count()):
        it = layout.itemAt(i)
        w, sub = it.widget(), it.layout()
        if w is not None:
            if w.isVisible() or not w.isHidden():
                out.append(w)
        elif sub is not None:
            reveal_items(sub, out, depth + 1)
    return out


def reveal(widgets, delay=0, step=45, ms=520, dy=22):
    """Fade and lift widgets into place one after another (the site's scroll reveal)."""
    for i, w in enumerate(widgets):
        if w.isHidden() or w.graphicsEffect() is not None:
            continue
        fx = _Rise(dy)
        w.setGraphicsEffect(fx)
        start = time.time() + (delay + min(i, 12) * step) / 1000
        timer = QTimer(w)
        timer.setInterval(15)

        def step_(w=w, fx=fx, start=start, timer=timer):
            try:
                k = (time.time() - start) / (ms / 1000)
                if k <= 0:
                    return
                fx.k = clamp(k)
                fx.update()
                if k >= 1:
                    timer.stop()
                    timer.deleteLater()
                    if w.graphicsEffect() is fx:
                        w.setGraphicsEffect(None)
            except RuntimeError:                   # widget went away mid-animation
                pass

        timer.timeout.connect(step_)
        timer.start()


# ---------------------------------------------------------------- page transitions
class Curtain(QWidget):
    """Covers the window with a snapshot of the old screen and takes it away: a scan line that
    sweeps down between pages, a quick fade-and-lift, or an iris that opens after the intro."""

    def __init__(self, parent, pixmap, style="fade", done=None):
        super().__init__(parent)
        self.pm, self.style, self.done = pixmap, style, done
        self.k = 0.0
        self.setGeometry(parent.rect())
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.show()
        self.raise_()
        ms = {"iris": 700, "scan": 480}.get(style, 240)
        curve = QEasingCurve.Type.OutCubic if style == "fade" else QEasingCurve.Type.InOutCubic
        _tween(self, 0, 1, ms, self._step, curve, self._end)

    def _step(self, v):
        self.k = v
        self.update()

    def _end(self):
        self.hide()
        self.deleteLater()
        if self.done:
            self.done()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.style == "iris":
            r = QRectF(self.rect())
            radius = math.hypot(r.width(), r.height()) / 2 * self.k + 1
            hole = QPainterPath()
            hole.addEllipse(r.center(), radius, radius)
            full = QPainterPath()
            full.addRect(r)
            p.setClipPath(full.subtracted(hole))
            p.drawPixmap(0, 0, self.pm)
            p.setClipping(False)
            p.setPen(QPen(T.qc(T.ACCENT, int(220 * (1 - self.k))), 3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(r.center(), radius, radius)
        elif self.style == "scan":
            # a scan line sweeps down; the new page is behind it, the old one below it
            r = QRectF(self.rect())
            y = r.height() * self.k
            p.setClipRect(QRectF(0, y, r.width(), r.height() - y))
            p.setOpacity(1 - 0.35 * self.k)
            p.drawPixmap(0, 0, self.pm)
            p.setOpacity(1)
            p.setClipping(False)
            a = math.sin(math.pi * self.k)
            g = QLinearGradient(0, y - 90, 0, y)
            g.setColorAt(0, T.qc(T.ACCENT, 0))
            g.setColorAt(1, T.qc(T.ACCENT, int(40 * a)))
            p.fillRect(QRectF(0, y - 90, r.width(), 90), g)
            beam = QLinearGradient(0, 0, r.width(), 0)
            beam.setColorAt(0, T.qc(T.ACCENT, 0))
            beam.setColorAt(0.5, T.qc(T.ACCENT, int(255 * a)))
            beam.setColorAt(1, T.qc(T.ACCENT, 0))
            p.setPen(QPen(beam, 2))
            p.drawLine(QPointF(0, y), QPointF(r.width(), y))
        else:
            p.setOpacity(1 - self.k)
            p.drawPixmap(0, int(-10 * self.k), self.pm)
        p.end()


# ---------------------------------------------------------------- launch intro
class Intro(QWidget):
    """The launch intro, in the website's words. A short boot log types itself out while the
    models load, then the particle eye opens, a scan line reads it, it blinks to show it's live,
    and the brackets close in as it folds into the Sentra logo above the wordmark."""
    LENGTH = 3.9                                             # seconds before the app may move on
    BOOT = (("SENTRA  //  SECURE BOOT", None, None),
            ("interface", "ok", T.ACCENT),
            ("camera driver", "ready", T.ACCENT),
            ("face landmarker  ·  478 pts", "ok", T.ACCENT),
            ("liveness challenge", "armed", T.WARN),
            ("template vault  ·  1024 bits", "sealed", T.ACCENT))

    def __init__(self):
        super().__init__()
        self.t0 = time.time()
        self.status = "Loading recognition models..."
        self.error = None
        self.eye = None
        self.timer = QTimer(self, interval=16, timeout=self.update)
        self.timer.start()

    def restart(self):
        self.t0 = time.time()

    def elapsed(self):
        return time.time() - self.t0

    def done(self):
        return self.elapsed() >= self.LENGTH

    def fail(self, msg):
        self.error = f"Couldn't start: {msg}"

    def hideEvent(self, e):
        self.timer.stop()                                    # nothing to animate once the app moved on
        super().hideEvent(e)

    def showEvent(self, e):
        self.timer.start()
        super().showEvent(e)

    def _logo(self, size):
        if getattr(self, "_logo_pm", None) is None or self._logo_size != size:
            from .widgets import svg_pixmap
            self._logo_pm, self._logo_size = svg_pixmap("logo.svg", size), size
        return self._logo_pm

    def _boot(self, p, t, W_, H_):
        """Typed boot log on the left, fading as the eye takes over."""
        fade = 1 - out_cubic((t - 1.05) / 0.4)
        if fade <= 0:
            return
        mono = QFont("Cascadia Mono")
        if not QFontMetrics(mono).inFontUcs4(ord("A")):
            mono = QFont("Consolas")
        mono.setPixelSize(13)
        mono.setStyleHint(QFont.StyleHint.Monospace)
        p.setFont(mono)
        fm = QFontMetrics(mono)
        x0, y0, lh = 64, H_ - 64 - len(self.BOOT) * 24, 24
        for i, (txt, res, col) in enumerate(self.BOOT):
            k = clamp((t - 0.05 - i * 0.13) / 0.12)
            if k <= 0:
                break
            y = y0 + i * lh
            p.setOpacity(fade * k)
            if res is None:
                f = QFont(mono)
                f.setBold(True)
                f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2)
                p.setFont(f)
                p.setPen(QColor(T.TEXT))
                p.drawText(QPointF(x0, y), txt)
                p.setFont(mono)
                continue
            shown = txt[:max(1, int(len(txt) * clamp(k * 1.4)))]
            p.setPen(QColor(T.MUTED))
            p.drawText(QPointF(x0, y), f">  {shown}")
            dots_x = x0 + fm.horizontalAdvance(">  " + txt) + 10
            end_x = x0 + 330
            if k >= 1:
                p.setPen(QColor("#2C3240"))
                p.drawText(QPointF(dots_x, y), "." * max(0, int((end_x - dots_x) / fm.horizontalAdvance("."))))
                p.setPen(QColor(col))
                p.drawText(QPointF(end_x + 8, y), res.upper())
        p.setOpacity(1)

    def paintEvent(self, _):
        from .particles import ParticleEye, W as EW, H as EH
        if self.eye is None:
            self.eye = ParticleEye(density=1.0)
        t = self.elapsed()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W_, H_ = self.width(), self.height()
        cx = W_ / 2
        mint = QColor(T.ACCENT)

        # the eye folds up into the logo position once it has been read
        shrink = in_out((t - 2.75) / 0.6)
        base_scale = min(W_ / 30, H_ / 19)
        scale = base_scale * (1 - 0.82 * shrink)
        cy = H_ * 0.46 - 120 * shrink

        # glow behind the eye
        glow = QRadialGradient(QPointF(cx, cy), 340 * (1 - 0.5 * shrink) + 40)
        glow.setColorAt(0, T.qc(T.ACCENT, int(52 * out_cubic((t - 0.8) / 0.9))))
        glow.setColorAt(1, T.qc(T.ACCENT, 0))
        p.fillRect(self.rect(), glow)

        self._boot(p, t, W_, H_)

        # the particle eye: fades in shut, opens, gets scanned, blinks, then hands over to the logo
        LOGO = 120
        logo_k = out_cubic((t - 3.1) / 0.35)
        eye_a = out_cubic((t - 0.85) / 0.5) * (1 - out_cubic((t - 2.95) / 0.3))
        if eye_a > 0.01:
            opening = out_cubic((t - 1.0) / 0.55)
            b = clamp((t - 2.35) / 0.3)
            blink = math.sin(math.pi * b) if 0 < b < 1 else 0.0
            s = clamp((t - 1.45) / 0.8)
            scan = (EH * 1.5 - in_out(s) * EH * 3.0) if 0 < s < 1 else None
            look = (0.35 * math.sin(t * 1.3), 0.12 * math.sin(t * 0.9)) if t < 2.3 else (0.0, 0.0)
            self.eye.render(p, cx, cy, scale, mint, t=t, open_=opening * (1 - 0.96 * blink), look=look,
                            pupil=1.0 + 0.12 * math.sin(t * 2), scan=scan, alpha=eye_a,
                            hud=eye_a * out_cubic((t - 1.2) / 0.5), yaw=0.18 * (1 - out_cubic((t - 0.9) / 1.6)),
                            size=1.0)
            if scan is not None:                              # the scan beam itself
                y = cy - scan * scale
                a = math.sin(math.pi * s)
                g = QLinearGradient(0, y - 40, 0, y)
                g.setColorAt(0, T.qc(T.ACCENT, 0))
                g.setColorAt(1, T.qc(T.ACCENT, int(46 * a)))
                half = EW * scale + 70
                p.fillRect(QRectF(cx - half, y - 40, half * 2, 40), g)
                pen = QPen(T.qc(T.ACCENT, int(230 * a)), 2)
                p.setPen(pen)
                p.drawLine(QPointF(cx - half, y), QPointF(cx + half, y))

        # corner brackets fly in around the eye, then close in to become the logo's brackets
        bk = out_back((t - 1.15) / 0.45)
        bfade = 1 - logo_k
        if bk > 0 and bfade > 0:
            half = LOGO * 21 / 64
            lerp = lambda a, b: a + (b - a) * shrink
            bw, bh = lerp(EW * base_scale + 56, half), lerp(EH * base_scale * 1.25 + 40, half)
            arm = lerp(34, LOGO * 11 / 64)
            col = mix(T.TEXT, T.ACCENT, shrink)
            col.setAlpha(int(230 * bfade))
            pen = QPen(col, lerp(3, LOGO * 4.2 / 64))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                off = (1 - bk) * 60
                x, y = cx + sx * (bw + off), cy + sy * (bh + off)
                p.drawLine(QPointF(x, y), QPointF(x - sx * arm, y))
                p.drawLine(QPointF(x, y), QPointF(x, y - sy * arm))
        if logo_k > 0:
            sc = 0.86 + 0.14 * out_back((t - 3.1) / 0.45)
            pm = self._logo(LOGO)
            p.save()
            p.setOpacity(logo_k)
            p.translate(cx, cy)
            p.scale(sc, sc)
            p.drawPixmap(QRectF(-LOGO / 2, -LOGO / 2, LOGO, LOGO), pm, QRectF(pm.rect()))
            p.restore()

        # status tag under the eye while reading
        tag_a = clamp((t - 1.3) / 0.3) * (1 - clamp((t - 2.75) / 0.25))
        if tag_a > 0:
            f = T.body_font(12, W.Bold)
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.6)
            p.setFont(f)
            live = t > 2.45
            txt = "LIVE  ·  BLINK SEEN" if live else f"READING EYE REGION  {int(100 * clamp((t - 1.45) / 0.8))}%"
            col = T.ACCENT if live else T.MUTED
            y = cy + EH * base_scale * 1.25 + 74
            fm = QFontMetrics(f)
            tw = fm.horizontalAdvance(txt) + 44
            pill = QRectF(cx - tw / 2, y - 4, tw, 30)
            p.setPen(QPen(T.qc(col, int(110 * tag_a)), 1))
            p.setBrush(T.qc("#06070A", int(200 * tag_a)))
            p.drawRoundedRect(pill, 15, 15)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.qc(col, int(255 * tag_a)))
            p.drawEllipse(QPointF(pill.left() + 16, pill.center().y()), 4, 4)
            p.setPen(T.qc(col, int(255 * tag_a)))
            p.drawText(pill.adjusted(26, 0, 0, 0), Qt.AlignmentFlag.AlignCenter, txt)

        # wordmark letters rise in one after another
        word = "SENTRA"
        f = T.display_font(52, W.Black)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 14)
        fm = QFontMetrics(f)
        total = fm.horizontalAdvance(word)
        x = cx - total / 2 + 7
        base = H_ * 0.46 + 70
        p.setFont(f)
        for i, ch in enumerate(word):
            k = clamp((t - 2.95 - i * 0.06) / 0.45)
            adv = fm.horizontalAdvance(ch)
            if k > 0:
                p.setPen(T.qc(T.TEXT, int(255 * min(1, k * 1.6))))
                p.drawText(QPointF(x, base + 34 * (1 - out_back(k, 1.4))), ch)
            x += adv
        sub_k = out_cubic((t - 3.35) / 0.45)
        if sub_k > 0:
            p.setFont(T.body_font(15))
            p.setPen(T.qc(T.MUTED, int(255 * sub_k)))
            p.drawText(QRectF(0, base + 22 + 10 * (1 - sub_k), W_, 24), Qt.AlignmentFlag.AlignCenter,
                       "Your screen. Guarded by your eyes.")

        # loading bar, only if the models are still loading after the intro
        lk = out_cubic((t - 3.8) / 0.4)
        if lk > 0 or self.error:
            y = base + 84
            if self.error:
                p.setFont(T.body_font(14, W.DemiBold))
                p.setPen(QColor(T.DANGER))
                p.drawText(QRectF(60, y - 6, W_ - 120, 60), Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap,
                           self.error)
            else:
                bw = 260
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(T.qc(T.SURFACE_3, int(255 * lk)))
                p.drawRoundedRect(QRectF(cx - bw / 2, y, bw, 4), 2, 2)
                k = (t * 0.7) % 1.0
                seg = bw * 0.35
                x0 = cx - bw / 2 - seg + (bw + seg) * k
                l, r_ = max(cx - bw / 2, x0), min(cx + bw / 2, x0 + seg)
                if r_ > l:
                    p.setBrush(T.qc(T.ACCENT, int(255 * lk)))
                    p.drawRoundedRect(QRectF(l, y, r_ - l, 4), 2, 2)
                p.setFont(T.body_font(13))
                p.setPen(T.qc(T.MUTED, int(255 * lk)))
                p.drawText(QRectF(0, y + 14, W_, 22), Qt.AlignmentFlag.AlignCenter, self.status)
        p.end()


# ---------------------------------------------------------------- sidebar indicator
class NavIndicator(QWidget):
    """The highlight behind the selected sidebar item; it glides to the new item."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._anim = None

    def move_to(self, rect, animate=True):
        if not animate or not self.isVisible() or self.width() == 0:
            self.setGeometry(rect)
            self.show()
            return
        start = self.geometry()
        stop(self._anim)

        def step(k):
            self.setGeometry(int(start.x() + (rect.x() - start.x()) * k), int(start.y() + (rect.y() - start.y()) * k),
                             rect.width(), rect.height())
        self._anim = _tween(self, 0, 1, 320, step, QEasingCurve.Type.OutBack)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        g = QLinearGradient(r.left(), 0, r.right(), 0)
        g.setColorAt(0, T.qc(T.ACCENT, 34))
        g.setColorAt(0.6, QColor(T.SURFACE_3))
        g.setColorAt(1, QColor(T.SURFACE_3))
        p.setPen(QPen(QColor("#2A2F3A"), 1))
        p.setBrush(g)
        p.drawRoundedRect(r, 10, 10)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(T.ACCENT))
        p.drawRoundedRect(QRectF(r.left() + 6, r.center().y() - 9, 4, 18), 2, 2)
        p.end()
