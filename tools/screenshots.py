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
    """Abstract stand-in for a camera frame (no real face is used in screenshots)."""
    img = QImage(w, h, QImage.Format.Format_RGB888)
    p = QPainter(img)
    g = QLinearGradient(0, 0, w, h)
    g.setColorAt(0, QColor("#1b2330"))
    g.setColorAt(1, QColor("#0b0e13"))
    p.fillRect(0, 0, w, h, g)
    p.setPen(QColor(0, 0, 0, 0))
    p.setBrush(QColor("#2a3342"))
    p.drawEllipse(w // 2 - 120, h // 2 - 150, 240, 300)       # head silhouette
    p.setBrush(QColor("#3a4658"))
    p.drawEllipse(w // 2 - 80, h // 2 - 50, 50, 22)           # eyes
    p.drawEllipse(w // 2 + 30, h // 2 - 50, 50, 22)
    p.setBrush(QColor("#0e1218"))
    p.drawEllipse(w // 2 - 62, h // 2 - 46, 14, 14)
    p.drawEllipse(w // 2 + 48, h // 2 - 46, 14, 14)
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

    win.shield.resize(QSize(1600, 900))
    win.shield.setGeometry(0, 0, 1600, 900)
    win.shield.grab().save(os.path.join(OUT, "shield.png"))
    print("saved shield")
    win.tray.hide()
    app.quit()


if __name__ == "__main__":
    main()
