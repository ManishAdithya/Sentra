"""The particle eye: the same eye as the website's 3D hero, drawn with QPainter.

Iris fibres, a pupil rim, the limbus, eyelids with landmark dots, a brow and HUD rings are
precomputed once as points in "eye units" (the eye is 2*W wide). render() places them for one
frame: the lids open and close (blink), the iris follows a look offset and is clipped by the lids,
a scan line can brighten a band, the rings turn and the whole eye can lean a little in 3D.
Points are drawn in a few brightness buckets with drawPoints, so a frame costs a handful of calls."""
import math

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPen, QPolygonF

W, H = 4.6, 2.25            # eye half-width and lid height, as on the website

IRIS, LID_UP, LID_LO, HUD, BROW, GLINT = range(6)


def _lid(x):
    u = np.clip(x / W, -1, 1)
    return H * np.power(np.maximum(0.0, 1 - u * u), 0.8)


class ParticleEye:
    def __init__(self, density=1.0, hud=True, brow=True, seed=5):
        rng = np.random.default_rng(seed)
        xs, ys, kind, bright, big, spin = [], [], [], [], [], []

        def add(x, y, k, b, s=0, sp=0.0):
            xs.append(x); ys.append(y); kind.append(k); bright.append(b); big.append(s); spin.append(sp)

        fib = max(60, int(240 * density))
        for f in range(fib):
            a0 = f / fib * math.tau
            crypt = 0.4 if rng.random() < 0.12 else 1.0
            wob = (rng.random() - 0.5) * 0.18
            for k in range(9):
                t = min(1.0, (k + rng.random() * 0.9) / 8.4)
                r = 1.0 + t * 1.58 + rng.normal(0, 0.02)
                a = a0 + wob * t + rng.normal(0, 0.004)
                collar = math.exp(-((r - 1.6) / 0.14) ** 2)
                b = (0.35 + 0.45 * (1 - t) + 0.8 * collar) * crypt * (0.65 + rng.random() * 0.4)
                add(math.cos(a) * r, math.sin(a) * r, IRIS, b)
        for i in range(int(150 * density)):                         # pupil rim
            a = i / (150 * density) * math.tau
            add(math.cos(a), math.sin(a), IRIS, 1.0, 1)
        for i in range(int(220 * density)):                         # limbus
            a = rng.random() * math.tau
            r = 2.62 + rng.normal(0, 0.04)
            add(math.cos(a) * r, math.sin(a) * r, IRIS, 0.7)
        for i in range(14):                                          # glint
            add(0.75 + rng.normal(0, 0.12), 0.8 + rng.normal(0, 0.1), GLINT, 1.2, 1)
        n_lid = int(110 * density) + 20
        for k in (LID_UP, LID_LO):
            for i in range(n_lid + 1):
                x = -W + 2 * W * i / n_lid
                lm = i % max(1, n_lid // 8) == 0
                add(x, 0.0, k, 1.4 if lm else 0.9, 1 if lm else 0)
        if brow:
            for i in range(int(200 * density)):
                t = rng.random()
                add(-W * 0.95 + t * W * 2.05, 3.05 + math.sin(t * math.pi) * 0.75 - t * 0.25 + rng.normal(0, 0.15),
                    BROW, 0.3 + rng.random() * 0.25)
        if hud:
            def ring(r, n, sp, b, gaps=0, s=0):
                for i in range(n):
                    a = i / n * math.tau
                    if gaps and math.sin(a * gaps) < -0.2:
                        continue
                    add(math.cos(a) * r, math.sin(a) * r, HUD, b, s, sp)
            ring(5.6, int(300 * density) + 60, 0.05, 0.45, 6)
            ring(6.3, 72, -0.03, 0.6, 0, 1)
            for i in range(int(150 * density) + 30):
                a = -0.5 + i / (150 * density + 30) * 1.25
                add(math.cos(a) * 5.15, math.sin(a) * 5.15, HUD, 1.0, 0, 0.16)
            for i in range(int(90 * density) + 20):
                a = 2.6 + i / (90 * density + 20) * 0.9
                add(math.cos(a) * 5.15, math.sin(a) * 5.15, HUD, 0.85, 0, 0.16)

        self.x = np.array(xs, float)
        self.y = np.array(ys, float)
        self.kind = np.array(kind)
        self.bright = np.array(bright, float)
        self.big = np.array(big, bool)
        self.spin = np.array(spin, float)
        self.r0 = np.hypot(self.x, self.y)
        self.a0 = np.arctan2(self.y, self.x)
        self.jit = rng.normal(0, 0.025, len(xs))

    def render(self, p, cx, cy, scale, color, t=0.0, open_=1.0, look=(0.0, 0.0), pupil=1.0, scan=None,
               alpha=1.0, hud=1.0, yaw=0.0, pitch=0.0, size=1.0, highlight=None):
        """Draw one frame. scale = pixels per eye unit. open_ in 0..1, scan = lid-space y of the
        scan line or None. highlight: an optional second colour mixed into the landmarks."""
        k, x, y = self.kind, self.x.copy(), self.y.copy()
        a = self.bright * alpha
        iris = (k == IRIS) | (k == GLINT)
        # iris: pupil size, slow swirl, look offset, then clipped by the lids
        m = k == IRIS
        r = self.r0[m]
        tt = np.clip((r - 1.0) / 1.58, 0, 1)
        nr = np.where(r > 2.5, r, np.where(np.abs(r - 1.0) < 0.05, pupil, pupil + 0.05 + (2.58 - pupil - 0.05) * tt))
        ang = self.a0[m] + t * 0.05 * (1 - tt)
        x[m], y[m] = np.cos(ang) * nr, np.sin(ang) * nr
        x[iris] += look[0]
        y[iris] += look[1]
        top = _lid(x[iris]) * open_
        bot = -top * 0.82
        yi = y[iris]
        vis = np.clip((yi - bot) / 0.14 + 0.15, 0, 1) * np.clip((top - yi) / 0.14 + 0.15, 0, 1)
        a[iris] *= vis
        # lids
        up, lo = k == LID_UP, k == LID_LO
        y[up] = _lid(x[up]) * (0.06 + 0.94 * open_) + self.jit[up]
        y[lo] = -_lid(x[lo]) * (0.06 + 0.76 * open_) + self.jit[lo]
        # rings turn
        h = k == HUD
        if h.any():
            ang = self.a0[h] + t * self.spin[h]
            x[h], y[h] = np.cos(ang) * self.r0[h], np.sin(ang) * self.r0[h]
            a[h] *= hud
        a[k == BROW] *= hud
        # scan line
        if scan is not None:
            sc = np.exp(-((y - scan) * 2.2) ** 2) * (k != HUD)
            a = a + sc * 1.1
        else:
            sc = None
        # a gentle 3D lean (yaw around the vertical axis, pitch around the horizontal)
        z = x * math.sin(yaw) + y * math.sin(pitch) - (k == HUD) * 0.6
        persp = 1 / (1 + z * 0.035)
        px = cx + x * math.cos(yaw) * scale * persp
        py = cy - y * math.cos(pitch) * scale * persp

        # draw in buckets: (big?, brightness level)
        a = np.clip(a, 0, 1.6)
        levels = np.minimum((a * 4).astype(int), 6)
        base = QColor(color)
        hi = QColor(highlight) if highlight else QColor("#E9FFF7")
        for is_big in (False, True):
            for lv in range(1, 7):
                sel = (levels == lv) & (self.big == is_big)
                if not sel.any():
                    continue
                c = QColor(base) if not is_big else QColor(
                    int(base.red() * 0.4 + hi.red() * 0.6), int(base.green() * 0.4 + hi.green() * 0.6),
                    int(base.blue() * 0.4 + hi.blue() * 0.6))
                c.setAlphaF(min(1.0, lv / 4.6))
                pen = QPen(c, (2.6 if is_big else 1.55) * size * max(0.6, scale / 30))
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                p.drawPoints(QPolygonF([QPointF(u, v) for u, v in zip(px[sel].tolist(), py[sel].tolist())]))
