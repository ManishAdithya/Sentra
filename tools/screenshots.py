"""Render every Sentra screen to PNG without a camera or models (for review and the website).

    python tools/screenshots.py [out_dir]
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
from PySide6.QtWidgets import QApplication

OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "docs", "img")


class FakeStore:
    def __init__(self):
        self.db = {"Manish": {"enrolled": "2026-12-03 22:10:33"}}


class FakeAuth:
    store = FakeStore()

    def exists(self, u):
        return u in self.store.db


def fake_frame(w=640, h=480):
    """A friendly illustrated person as a stand-in camera frame (no real face is used in screenshots)."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QPainterPath, QPen, QRadialGradient
    img = QImage(w, h, QImage.Format.Format_RGB888)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    wall = QLinearGradient(0, 0, 0, h)
    wall.setColorAt(0, QColor("#3A4656"))
    wall.setColorAt(1, QColor("#252D38"))
    p.fillRect(0, 0, w, h, wall)
    lamp = QRadialGradient(QPointF(w * 0.82, h * 0.15), w * 0.45)
    lamp.setColorAt(0, QColor(255, 214, 160, 90))
    lamp.setColorAt(1, QColor(255, 214, 160, 0))
    p.fillRect(0, 0, w, h, lamp)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#4E5D70"))                                   # window frame behind
    p.drawRoundedRect(QRectF(w * 0.06, h * 0.1, w * 0.2, h * 0.36), 8, 8)
    p.setBrush(QColor("#7FA7C9"))
    p.drawRoundedRect(QRectF(w * 0.075, h * 0.125, w * 0.17, h * 0.31), 5, 5)
    cx = w / 2
    skin, shade = QColor("#E2AE88"), QColor("#C98F6B")
    # shoulders in a hoodie
    p.setBrush(QColor("#2F7F74"))
    p.drawRoundedRect(QRectF(cx - 190, h * 0.76, 380, 260), 120, 120)
    p.setBrush(QColor("#27695F"))
    p.drawEllipse(QPointF(cx, h * 0.80), 70, 26)
    # neck
    p.setBrush(shade)
    p.drawRoundedRect(QRectF(cx - 38, h * 0.62, 76, 90), 30, 30)
    # ears and head
    p.setBrush(skin)
    p.drawEllipse(QPointF(cx - 98, h * 0.47), 20, 28)
    p.drawEllipse(QPointF(cx + 98, h * 0.47), 20, 28)
    p.drawEllipse(QRectF(cx - 100, h * 0.22, 200, 245))
    # hair
    hair = QPainterPath()
    hair.moveTo(cx - 104, h * 0.47)
    hair.cubicTo(cx - 118, h * 0.12, cx + 118, h * 0.12, cx + 104, h * 0.47)
    hair.cubicTo(cx + 96, h * 0.34, cx + 60, h * 0.30, cx + 20, h * 0.31)
    hair.cubicTo(cx - 30, h * 0.32, cx - 70, h * 0.27, cx - 90, h * 0.38)
    hair.closeSubpath()
    p.setBrush(QColor("#3B2A22"))
    p.drawPath(hair)
    ey = h * 0.44
    # brows
    pen = QPen(QColor("#3B2A22"), 6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    for sx in (-1, 1):
        p.drawLine(QPointF(cx + sx * 22, ey - 26), QPointF(cx + sx * 60, ey - 30))
    p.setPen(Qt.PenStyle.NoPen)
    # eyes
    for sx in (-1, 1):
        ex = cx + sx * 42
        p.setBrush(QColor("#FBFBF8"))
        p.drawEllipse(QPointF(ex, ey), 19, 11)
        p.setBrush(QColor("#5A3B26"))
        p.drawEllipse(QPointF(ex, ey + 1), 9, 9)
        p.setBrush(QColor("#1A120D"))
        p.drawEllipse(QPointF(ex, ey + 1), 4.5, 4.5)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(ex + 3, ey - 3), 2.4, 2.4)
    # cheeks, nose, smile
    p.setBrush(QColor(232, 120, 110, 70))
    p.drawEllipse(QPointF(cx - 58, h * 0.55), 18, 10)
    p.drawEllipse(QPointF(cx + 58, h * 0.55), 18, 10)
    p.setPen(QPen(shade, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.setBrush(Qt.BrushStyle.NoBrush)
    nose = QPainterPath()
    nose.moveTo(cx - 2, ey + 14)
    nose.cubicTo(cx - 8, ey + 34, cx - 10, ey + 42, cx + 6, ey + 44)
    p.drawPath(nose)
    p.setPen(QPen(QColor("#8E4A3C"), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    smile = QPainterPath()
    smile.moveTo(cx - 30, h * 0.585)
    smile.cubicTo(cx - 14, h * 0.63, cx + 14, h * 0.63, cx + 30, h * 0.585)
    p.drawPath(smile)
    p.end()
    return img


BAND = [[0.66, 0.36], [0.34, 0.36], [0.34, 0.52], [0.66, 0.52]]


def pump(app, s=0.4):
    end = time.time() + s
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def main():
    os.makedirs(OUT, exist_ok=True)
    app = QApplication(sys.argv[:1])
    from sentra.app import window as wmod
    from sentra.app.theme import body_font, stylesheet
    wmod.ModelLoader.start = lambda self: None               # no models needed
    app.setFont(body_font(14))
    app.setStyleSheet(stylesheet())
    win = wmod.MainWindow(dry_run=False)
    win.auth = FakeAuth()
    win.cfg.user = "Manish"
    win.tray.hide()
    win.show()
    pump(app)

    def shot(name, wait=1.5):
        pump(app, wait)
        win.grab().save(os.path.join(OUT, f"{name}.png"))
        print("saved", name)

    shot("splash", 3.6)
    win.p["welcome"].set_has_users(True)
    win.goto("welcome"); shot("welcome")
    pr = win.p["profile"]
    win.goto("profile"); pr.name.setText("Manish"); pr.pin1.text = "4321"; pr.pin2.text = "43"; pr.update()
    shot("profile")
    win.goto("pin"); win.p["pin"].prepare("Manish"); win.p["pin"].pin.text = "4321"; shot("pin")

    cap = win.p["capture"]
    win.goto("capture"); cap.start("verify", "Manish")
    cap.update_frame(fake_frame(), {"box": BAND, "challenge": {"required": 2, "seen": 1, "remaining": 3.1, "window": 5}})
    shot("blink")
    cap.start("enrol", "Manish")
    cap.update_frame(fake_frame(), {"box": BAND, "progress": 0.65})
    shot("enrol")

    home = win.p["home"]
    win.goto("home")
    home.set_guarding(False, False); win.sidebar.set_status("off", "Manish"); shot("home_off")
    home.set_guarding(True, False)
    home.cam.set_frame(fake_frame(), BAND, "#2FF5B9")
    home.uptime.set("1:24:07", ""); home.locks.set("3", "")
    win.sidebar.set_status("owner", "Manish"); home.set_state("owner", 0.79, win.cfg); pump(app, 1.2); shot("home_owner")
    home.cam.set_frame(fake_frame(), BAND, "#FF4D5E")
    win.sidebar.set_status("stranger", "Manish"); home.set_state("stranger", 0.58, win.cfg); pump(app, 1.2); shot("home_stranger")

    win.goto("activity"); shot("activity")
    win.goto("settings"); shot("settings")

    from PySide6.QtCore import QRect
    win.shield.center_rect = QRect(0, 0, 1280, 620)                # frame the message in the image itself
    win.shield.setGeometry(0, 0, 1280, 620)
    win.shield.grab().save(os.path.join(OUT, "shield.png"))
    print("saved shield")
    win.tray.hide()
    app.quit()


if __name__ == "__main__":
    main()
