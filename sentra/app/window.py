"""Main window and controller: navigation, onboarding, arming, guarding, tray and shield."""
import time

from PySide6.QtCore import QPoint, QPropertyAnimation, QRect, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QFont, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QMenu, QStackedWidget, QSystemTrayIcon,
                               QVBoxLayout, QWidget)

from .. import autostart, paths
from ..config import Config
from . import theme as T
from .pages import (ActivityPage, CapturePage, ExistingPage, HomePage, PinPage, ProfilePage, SettingsPage,
                    SplashPage, WelcomePage, button, hbox, vbox)
from .motion import Backdrop, Curtain, NavIndicator
from .widgets import Dot, label, svg_pixmap
from .workers import CaptureWorker, EngineBridge, ModelLoader

W = QFont.Weight


# ------------------------------------------------------------------ chrome
class TitleBar(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win, self._drag = window, None
        self.setFixedHeight(46)
        mn = button("—", "TitleBtn")
        mn.clicked.connect(window.showMinimized)
        cl = button("✕", "TitleBtn")
        cl.setObjectName("TitleBtn")
        cl.setProperty("class", "close")
        cl.setStyleSheet(f"QPushButton:hover {{ background: {T.DANGER}; color: white; }}")
        cl.clicked.connect(window.close)
        self.setLayout(hbox(None, mn, cl, spacing=4, margins=(0, 8, 10, 0)))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.win.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self.win.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, _):
        self._drag = None


class Sidebar(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("Sidebar")
        self.setFixedWidth(232)
        mark = label("")
        mark.setPixmap(svg_pixmap("logo.svg", 38))
        word = label("SENTRA", T.display_font(21, W.Black))
        word.setStyleSheet("letter-spacing: 5px;")
        self.indicator = NavIndicator(self)
        self.group = QButtonGroup(self)
        self.btns = {}
        nav = QVBoxLayout()
        nav.setSpacing(4)
        for key, text in (("home", "Guard"), ("activity", "Activity"), ("settings", "Settings")):
            b = button(f"  {text}", "Nav")
            b.setCheckable(True)
            b.setFont(T.body_font(15, W.DemiBold))
            self.group.addButton(b)
            self.btns[key] = b
            nav.addWidget(b)
        self.dot = Dot(T.IDLE, 10)
        self.status = label("Not guarding", T.body_font(13, W.DemiBold))
        self.user = label("", T.body_font(12), "Muted")
        foot = QFrame()
        foot.setObjectName("CardRaised")
        foot.setLayout(vbox(hbox(self.dot, self.status, None, spacing=8), self.user, spacing=4,
                            margins=(14, 12, 14, 12)))
        self.setLayout(vbox(26, hbox(mark, word, None, spacing=10), 30, nav, None, foot, 10,
                            label("v1.0  ·  runs on this PC only", T.body_font(11), "Faint"),
                            spacing=0, margins=(18, 0, 18, 18)))

    def select(self, key, animate=True):
        b = self.btns[key]
        b.setChecked(True)
        if b.width() > 0 and b.isVisible():
            self.indicator.move_to(b.geometry(), animate)
            self.indicator.lower()

    def showEvent(self, e):
        super().showEvent(e)
        for k, b in self.btns.items():
            if b.isChecked():
                QTimer.singleShot(0, lambda k=k: self.select(k, animate=False))

    def set_status(self, state, user):
        self.dot.set_color(T.STATE_COLORS.get(state, T.IDLE))
        self.status.setText({"off": "Not guarding", "paused": "Paused", "locked": "Locked",
                             "owner": "Guarding · you", "checking": "Guarding · checking",
                             "away": "Guarding · away", "stranger": "Someone else!"}.get(state, state))
        self.user.setText(f"Profile: {user}" if user else "")


class Shield(QWidget):
    """Full-desktop privacy cover. Click hides it for shield_snooze_s."""

    def __init__(self, on_click):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint |
                         Qt.WindowType.Tool)
        self.on_click = on_click
        self.setWindowOpacity(0.0)
        self.fade = QPropertyAnimation(self, b"windowOpacity", self)
        self.fade.setDuration(220)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def present(self):
        geo = QRect()
        for s in QGuiApplication.screens():
            geo = geo.united(s.geometry())
        self.setGeometry(geo)
        self.show()
        self.raise_()
        self.fade.stop()
        self.fade.setStartValue(self.windowOpacity())
        self.fade.setEndValue(0.97)
        self.fade.start()

    def dismiss(self):
        self.fade.stop()
        self.setWindowOpacity(0.0)
        self.hide()

    def mousePressEvent(self, _):
        self.on_click()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(T.BG))
        prim = QGuiApplication.primaryScreen().geometry()
        r = getattr(self, "center_rect", None) or QRect(prim.topLeft() - self.geometry().topLeft(), prim.size())
        logo = svg_pixmap("logo.svg", 96)
        p.drawPixmap(r.center().x() - 48, r.center().y() - 170, logo)
        p.setPen(QColor(T.WARN))
        p.setFont(T.body_font(14, W.Bold))
        p.drawText(QRect(r.left(), r.center().y() - 50, r.width(), 24), Qt.AlignmentFlag.AlignCenter,
                   "P R I V A C Y   S H I E L D")
        p.setPen(QColor(T.TEXT))
        p.setFont(T.display_font(46, W.Black))
        p.drawText(QRect(r.left(), r.center().y() - 20, r.width(), 64), Qt.AlignmentFlag.AlignCenter,
                   "Someone's looking over your shoulder.")
        p.setPen(QColor(T.MUTED))
        p.setFont(T.body_font(17))
        p.drawText(QRect(r.left(), r.center().y() + 52, r.width(), 30), Qt.AlignmentFlag.AlignCenter,
                   "Your screen comes back when they step away. Click anywhere to dismiss it for a minute.")
        p.end()


def tray_icon(state):
    pm = svg_pixmap("logo.svg", 64, dpr=1.0)
    if state not in ("off",):
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor(T.BG))
        p.setBrush(QColor(T.STATE_COLORS.get(state, T.IDLE)))
        p.drawEllipse(38, 38, 24, 24)
        p.end()
    return QIcon(pm)


# ------------------------------------------------------------------ main window
class MainWindow(QWidget):
    def __init__(self, dry_run=None, startup=False):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Sentra")
        self.setWindowIcon(QIcon(svg_pixmap("logo.svg", 256, dpr=1.0)))
        self.setFixedSize(1120, 740)
        self.cfg = Config.load(dry_run=dry_run)
        self.startup = startup
        self.auth = self.engine = self.worker = None
        self.pending_pin = None
        self.guard_since = None
        self.state = "off"
        self.snooze_until = 0.0
        self.hidden_note_shown = False

        root = self.root = Backdrop(self)
        root.setGeometry(self.rect())
        self.sidebar = Sidebar()
        self.stack = QStackedWidget()
        self.title = TitleBar(self)
        content = vbox(self.title, self.stack, spacing=0)
        root.setLayout(hbox(self.sidebar, content, spacing=0))

        self.p = {
            "splash": SplashPage(), "welcome": WelcomePage(), "profile": ProfilePage(),
            "existing": ExistingPage(), "pin": PinPage(), "capture": CapturePage(),
            "home": HomePage(), "activity": ActivityPage(), "settings": SettingsPage(),
        }
        for page in self.p.values():
            self.stack.addWidget(page)
        self._wire()
        self.shield = Shield(self._snooze_shield)
        self._make_tray()
        self.preview_timer = QTimer(self, interval=100, timeout=self._tick)
        self.goto("splash")
        self.loader = ModelLoader()
        self.loader.loaded.connect(self._loaded)
        self.loader.failed.connect(self.p["splash"].fail)
        self.loader.start()

    # ---------------- wiring
    def _wire(self):
        p = self.p
        for key, b in self.sidebar.btns.items():
            b.clicked.connect(lambda _=False, k=key: self.goto(k))
        p["welcome"].setup.connect(lambda: self.goto("profile"))
        p["welcome"].existing.connect(self._choose_existing)
        p["profile"].back.connect(lambda: self.goto("welcome"))
        p["profile"].proceed.connect(self._enrol)
        p["existing"].back.connect(lambda: self.goto("welcome"))
        p["existing"].chosen.connect(self._use_profile)
        p["pin"].back.connect(lambda: self.goto("home"))
        p["pin"].submitted.connect(self._arm_with_pin)
        p["capture"].cancel.connect(self._cancel_capture)
        p["capture"].retry.connect(self._retry_capture)
        p["home"].start_stop.connect(self._start_stop)
        p["home"].lock_now.connect(lambda: self.engine and self.engine.lock_now())
        p["home"].pause.connect(lambda s: self.engine and self.engine.pause(s))
        p["home"].resume.connect(lambda: self.engine and self.engine.resume())
        p["settings"].switch_profile.connect(self._switch_profile)
        p["settings"].changed.connect(self._settings_changed)

    def goto(self, key):
        page = self.p[key]
        old = self.stack.currentWidget()
        snap = self.root.grab() if self.isVisible() and old is not None and old is not page else None
        main = key in ("home", "activity", "settings")
        was_main = self.sidebar.isVisible()
        self.sidebar.setVisible(main)
        if main:
            self.sidebar.select(key, animate=was_main)
        if key == "activity":
            page.user = self.cfg.user
        if key == "settings":
            rec = self.auth.store.db.get(self.cfg.user, {}) if self.auth else {}
            page.load(self.cfg, rec.get("enrolled", "")[:10], autostart.is_enabled())
        self.stack.setCurrentWidget(page)
        page.on_show()
        if snap is not None:
            Curtain(self.root, snap, "iris" if old is self.p["splash"] else "scan")
            page.play_in()

    # ---------------- startup / profiles
    def _loaded(self, auth):
        intro = self.p["splash"].intro
        if not intro.done():                          # let the intro finish first
            QTimer.singleShot(int((intro.LENGTH - intro.elapsed()) * 1000) + 60, lambda: self._loaded(auth))
            return
        self.auth = auth
        users = auth.store.db
        if self.cfg.user and self.cfg.user in users:
            self._enter_home()
            if self.startup:
                self._start_stop()
        else:
            self.p["welcome"].set_has_users(bool(users))
            self.goto("welcome")

    def _users(self):
        db = self.auth.store.db
        return sorted(((u, r.get("enrolled", "")[:10]) for u, r in db.items()), key=lambda x: x[1], reverse=True)

    def _choose_existing(self):
        self.p["existing"].set_users(self._users())
        self.goto("existing")

    def _use_profile(self, user):
        self.cfg.user = user
        self.cfg.save()
        self._enter_home()

    def _switch_profile(self):
        self._stop_guard()
        self.p["welcome"].set_has_users(bool(self.auth.store.db))
        self.goto("welcome")

    def _enter_home(self):
        self.sidebar.set_status(self.state, self.cfg.user)
        self.goto("home")

    # ---------------- enrolment
    def _enrol(self, name, pin):
        if self.auth.exists(name):
            self.p["profile"].show_error(f"'{name}' is already enrolled here. Pick another name, "
                                         "or go back and choose 'I'm already enrolled'.")
            return
        self._capture("enrol", name, pin)

    # ---------------- arming
    def _start_stop(self):
        if self.engine:
            self._stop_guard()
            return
        self.p["pin"].prepare(self.cfg.user)
        self.goto("pin")

    def _arm_with_pin(self, pin):
        self._capture("verify", self.cfg.user, pin)

    def _capture(self, mode, user, pin):
        self.pending = (mode, user, pin)
        self.p["capture"].start(mode, user)
        self.goto("capture")
        self.worker = CaptureWorker(self.auth, mode, user, pin, camera=self.cfg.camera)
        self.worker.frame.connect(self.p["capture"].update_frame)
        self.worker.done.connect(self._capture_done)
        self.worker.start()

    def _cancel_capture(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            return                                    # _capture_done will navigate
        mode = self.pending[0] if getattr(self, "pending", None) else "verify"
        self.goto("profile" if mode == "enrol" else "home")

    def _retry_capture(self):
        mode, user, pin = self.pending
        if mode == "verify":
            self.p["pin"].prepare(user)
            self.goto("pin")
        else:
            self._capture(mode, user, pin)

    def _capture_done(self, res):
        mode, user, pin = self.pending
        self.worker = None
        cap = self.p["capture"]
        reason = res.get("reason", "")
        if reason == "Cancelled":
            self.goto("profile" if mode == "enrol" else "home")
            return
        if mode == "enrol":
            if res.get("ok"):
                self.cfg.user = user
                self.cfg.save()
                cap.show_result(True, f"Welcome, {user}", "Your profile is ready. Next: start guarding. "
                                "You'll confirm it's you with your PIN and a blink.")
                QTimer.singleShot(1600, self._enter_home)
            else:
                cap.show_result(False, "Couldn't capture", reason)
            return
        score = res.get("score")
        if res.get("ok"):
            cap.show_result(True, "It's you", f"Match {score:.2f}. Guarding starts now.")
            self._begin_guard(user, pin, score)
            QTimer.singleShot(1100, self._enter_home)
            return
        if reason == "liveness failed":
            detail = (f"You blinked {res.get('blinks')} time(s); Sentra asked for {res.get('required')}. "
                      "Try again and blink at a normal pace.")
        elif score is not None and score < 0.58:
            detail = (f"Match {score:.2f} is what a different person scores. Check the PIN: it must be the one "
                      "you chose when you enrolled.")
        elif score is not None:
            detail = f"Match {score:.2f} was just under the bar. Face the camera in even light and try again."
        else:
            detail = reason
        cap.show_result(False, "That didn't work", detail)

    # ---------------- guarding
    def _begin_guard(self, user, pin, score):
        from ..engine import Engine
        from ..scorer import OwnerScorer
        dim = sum(p.W.shape[1] for p in self.auth.emb.proj.values())
        scorer = OwnerScorer.from_store(self.auth.store, user, pin, dim, window=self.cfg.window,
                                        min_window=self.cfg.min_window)
        del pin                                       # only the derived projection is kept
        self.auth.store.log(event="sentra_armed", user=user, score=round(score or 0, 4), dry_run=self.cfg.dry_run)
        self.bridge = EngineBridge()
        self.bridge.event.connect(self._engine_event)
        self.engine = Engine(self.cfg, self.auth, scorer, user, self.bridge)
        self.engine.start()
        self.guard_since = time.time()
        self.p["home"].set_guarding(True, self.cfg.dry_run)
        self._set_state("checking", None)
        self.preview_timer.start()
        self._refresh_tray()

    def _stop_guard(self):
        if not self.engine:
            return
        self.preview_timer.stop()
        eng, self.engine = self.engine, None
        eng.stop()
        self.shield.dismiss()
        self.auth.store.log(event="sentra_stopped", user=self.cfg.user)
        self.guard_since = None
        self.p["home"].set_guarding(False, self.cfg.dry_run)
        self._set_state("off", None)
        self._refresh_tray()

    def _engine_event(self, kind, payload):
        if kind == "state":
            self._set_state(payload["state"], payload["score"])
        elif kind == "shield_on":
            if self.cfg.shield_enabled and time.time() >= self.snooze_until:
                self.shield.present()
        elif kind == "shield_off":
            self.shield.dismiss()
        elif kind == "notice":
            self.tray.showMessage("Sentra", payload, tray_icon(self.state), 4000)
        elif kind == "error":
            self.tray.showMessage("Sentra", payload, QSystemTrayIcon.MessageIcon.Warning, 5000)

    def _set_state(self, state, score):
        changed = state != self.state
        self.state = state
        self.p["home"].set_state(state, score, self.cfg)
        self.sidebar.set_status(state, self.cfg.user)
        self.root.set_tint(T.STATE_COLORS.get(state, T.ACCENT) if state not in ("off", "locked", "paused") else T.ACCENT)
        if changed:
            self._refresh_tray()

    def _snooze_shield(self):
        self.snooze_until = time.time() + self.cfg.shield_snooze_s
        self.shield.dismiss()

    def _tick(self):
        home = self.p["home"]
        if self.engine:
            home.set_preview(self.engine.preview, T.STATE_COLORS.get(self.state, T.ACCENT))
            s = int(time.time() - self.guard_since)
            home.uptime.set(f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}", "")
            if self.engine.monitor.shield and self.cfg.shield_enabled and not self.shield.isVisible() \
                    and time.time() >= self.snooze_until:
                self.shield.present()                 # onlooker still there after a snooze
        home.locks.set(str(self._locks_today()), "")

    def _locks_today(self):
        import datetime as dt
        import json
        import os
        today, n = dt.date.today().strftime("%Y-%m-%d"), 0
        if os.path.exists(paths.AUDIT):
            with open(paths.AUDIT) as f:
                for line in f:
                    if '"sentra_lock"' in line and today in line and '"dry_run": false' in line:
                        n += json.loads(line).get("user") == self.cfg.user
        return n

    def _settings_changed(self):
        self.p["home"].mode_badge.setVisible(bool(self.engine) and self.cfg.dry_run)
        if not self.cfg.shield_enabled:
            self.shield.dismiss()

    # ---------------- tray
    def _make_tray(self):
        self.tray = QSystemTrayIcon(tray_icon("off"), self)
        m = QMenu()
        self.t_status = QAction("Sentra", m)
        self.t_status.setEnabled(False)
        m.addAction(self.t_status)
        m.addSeparator()
        m.addAction("Open Sentra", self.bring_to_front)
        self.t_toggle = m.addAction("Start guarding", self._tray_toggle)
        self.t_lock = m.addAction("Lock now", lambda: self.engine and self.engine.lock_now())
        self.t_pause = m.addAction("Pause 15 minutes", lambda: self.engine and self.engine.pause(15 * 60))
        self.t_resume = m.addAction("Resume", lambda: self.engine and self.engine.resume())
        m.addSeparator()
        m.addAction("Quit Sentra", self.quit)
        self.tray.setContextMenu(m)
        self.tray.activated.connect(lambda r: r == QSystemTrayIcon.ActivationReason.Trigger and self.bring_to_front())
        self.tray.show()
        self._refresh_tray()

    def _refresh_tray(self):
        on = self.engine is not None
        self.tray.setIcon(tray_icon(self.state))
        line = {"off": "Not guarding"}.get(self.state, T.STATE_WORDS.get(self.state, "").title())
        self.t_status.setText(f"Sentra  ·  {line}")
        self.tray.setToolTip(f"Sentra: {line}")
        self.t_toggle.setText("Stop guarding" if on else "Start guarding")
        self.t_lock.setVisible(on)
        self.t_pause.setVisible(on and self.state != "paused")
        self.t_resume.setVisible(on and self.state == "paused")

    def _tray_toggle(self):
        self.bring_to_front()
        if self.auth and self.cfg.user:
            if self.stack.currentWidget() not in (self.p["pin"], self.p["capture"]):
                self._start_stop()

    def bring_to_front(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, e):
        if self.engine:                              # keep guarding from the tray
            e.ignore()
            self.hide()
            if not self.hidden_note_shown:
                self.tray.showMessage("Sentra is still guarding", "It's in the tray. Right-click the eye to "
                                      "pause or quit.", tray_icon(self.state), 4000)
                self.hidden_note_shown = True
            return
        self.quit()

    def quit(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(3000)
        self._stop_guard()
        self.tray.hide()
        QApplication.quit()
