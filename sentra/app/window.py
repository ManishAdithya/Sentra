"""Main window and controller: navigation, onboarding, arming, guarding, tray and shield."""
import time

from PySide6.QtCore import QEvent, QPoint, QPropertyAnimation, QRect, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QFont, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QMenu, QStackedWidget, QSystemTrayIcon,
                               QVBoxLayout, QWidget)

from .. import autostart, paths, winapi
from ..config import Config
from . import theme as T
from .pages import (ActivityPage, CapturePage, ExistingPage, HomePage, PinPage, ProfilePage, QuestionPage,
                    SettingsPage, SplashPage, WelcomePage, button, hbox, vbox)
from .motion import Backdrop, Curtain, NavIndicator
from .widgets import Dot, label, svg_pixmap
from .workers import CaptureWorker, EngineBridge, ModelLoader, WindowsCheck

APPROVAL_S = 300          # an approval to add a new profile lasts this long
PIN_EYEBROW = {"verify": "START GUARDING", "add_look": "ADD A LOOK", "approve": "APPROVE NEW PROFILE",
               "revoke": "DELETE PROFILE"}
BACK_PAGE = {"enrol": "profile", "reset": "profile", "add_look": "settings", "approve": "welcome", "revoke": "settings"}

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
            b.installEventFilter(self)                          # keep the highlight on the checked item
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

    def eventFilter(self, obj, e):
        """The buttons get their final places only once the layout settles (after the window is
        shown or resized). Whenever the checked one moves, put the highlight back on it; otherwise
        it could stay where an early, provisional layout put it (e.g. on Settings while Guard shows)."""
        if e.type() in (QEvent.Type.Move, QEvent.Type.Resize) and obj.isChecked() and obj.width() > 0:
            self.indicator.move_to(obj.geometry(), animate=False)
            self.indicator.lower()
        return False

    def set_status(self, state, user):
        self.dot.set_color(T.STATE_COLORS.get(state, T.IDLE))
        self.status.setText({"off": "Not guarding", "paused": "Paused", "locked": "Locked",
                             "owner": "Guarding · you", "checking": "Guarding · checking",
                             "away": "Guarding · away", "stranger": "Someone else!"}.get(state, state))
        self.user.setText(f"Profile: {user}" if user else "")


class ShieldPane(QWidget):
    """The privacy cover for ONE screen. Each screen gets its own window, sized to that
    screen, so mixed DPI, portrait monitors and screens plugged in later are all covered."""

    def __init__(self, owner, screen):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint |
                         Qt.WindowType.Tool)
        self.owner, self.scr = owner, screen
        self.setWindowOpacity(0.0)
        self.fade = QPropertyAnimation(self, b"windowOpacity", self)
        self.fade.setDuration(220)

    def present(self):
        self.setScreen(self.scr)
        self.setGeometry(self.scr.geometry())
        self.show()
        self.raise_()
        self.fade.stop()
        self.fade.setStartValue(self.windowOpacity())
        self.fade.setEndValue(0.97 if self.owner.mode == "onlooker" else 1.0)
        self.fade.start()

    def dismiss(self):
        self.fade.stop()
        self.setWindowOpacity(0.0)
        self.hide()

    def mousePressEvent(self, _):
        self.owner.clicked()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(T.BG))
        r = self.rect()
        cover = self.owner.mode == "cover"
        logo = svg_pixmap("logo.svg", 96)
        p.drawPixmap(r.center().x() - 48, r.center().y() - 170, logo)
        p.setPen(QColor(T.DANGER if cover else T.WARN))
        p.setFont(T.body_font(14, W.Bold))
        p.drawText(QRect(r.left(), r.center().y() - 50, r.width(), 24), Qt.AlignmentFlag.AlignCenter,
                   "S C R E E N   C O V E R E D" if cover else "P R I V A C Y   S H I E L D")
        p.setPen(QColor(T.TEXT))
        p.setFont(T.display_font(42 if r.width() > 1000 else 30, W.Black))
        p.drawText(QRect(r.left() + 20, r.center().y() - 20, r.width() - 40, 64), Qt.AlignmentFlag.AlignCenter,
                   "Windows didn't lock." if cover else "Someone's looking over your shoulder.")
        p.setPen(QColor(T.MUTED))
        p.setFont(T.body_font(17))
        p.drawText(QRect(r.left() + 20, r.center().y() + 52, r.width() - 40, 60),
                   Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap,
                   "Sentra is trying again. Look at the camera: the screen comes back once it sees it's you."
                   if cover else "Your screen comes back when they step away. Click anywhere to dismiss it for a minute.")
        p.end()


class Shield:
    """All the cover windows together. mode "onlooker" (click to snooze) or "cover" (shown
    when Windows failed to lock; only the owner's face uncovers it)."""

    def __init__(self, on_click):
        self.on_click = on_click
        self.mode = "onlooker"
        self.shown = False
        self.panes = {}
        app = QGuiApplication.instance()
        app.screenAdded.connect(self._screens_changed)
        app.screenRemoved.connect(self._screens_changed)

    def _screens_changed(self, *_):
        for scr in list(self.panes):
            if scr not in QGuiApplication.screens():
                self.panes.pop(scr).deleteLater()
        if self.shown:
            self.present(self.mode)

    def present(self, mode="onlooker"):
        self.mode, self.shown = mode, True
        for scr in QGuiApplication.screens():
            pane = self.panes.get(scr)
            if pane is None:
                pane = self.panes[scr] = ShieldPane(self, scr)
                scr.geometryChanged.connect(lambda *_: self.shown and self.present(self.mode))
            pane.present()
            pane.update()

    def dismiss(self):
        self.shown = False
        for pane in self.panes.values():
            pane.dismiss()

    def isVisible(self):
        return self.shown

    def clicked(self):
        if self.mode == "onlooker":
            self.on_click()


class GuardGaze:
    """The dot challenge while guarding (a face came back, or a new face). The engine sends the
    targets; this shows them full screen on the same schedule (get-ready first, then one spot per
    1.2 s) while the engine measures the eyes."""

    def __init__(self):
        from .pages import GazeDot
        self.view = GazeDot(lambda: None)                      # Esc only hides it; the check then fails
        self.timer = QTimer(interval=30, timeout=self._tick)
        self.targets, self.start, self.lead, self.seconds = [], 0.0, 0.0, 6.0

    def begin(self, payload):
        self.targets, self.lead, self.seconds = payload["targets"], payload["lead"], payload["seconds"]
        self.start = time.monotonic()
        self.view.heading = ("Welcome back. Follow the dot with your eyes." if payload.get("reason") == "returned"
                             else "Someone new? Follow the dot with your eyes.")
        self.view.present(QGuiApplication.primaryScreen())
        self.timer.start()
        self._tick()

    def stop(self):
        self.timer.stop()
        self.view.hide()

    def _tick(self):
        el = time.monotonic() - self.start - self.lead
        if el > self.seconds + 1.0 or not self.targets:
            self.stop()
            return
        k = min(max(int(el / (self.seconds / len(self.targets))), 0), len(self.targets) - 1)
        self.view.set_dot(tuple(self.targets[k]), 1.0 - max(el, 0.0) / self.seconds, ready=el < 0)


class ChallengePrompt(QWidget):
    """Small always-on-top card: "Blink twice now", with the time left."""

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint |
                         Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(420, 120)
        self.blinks, self.until = 2, 0.0
        self.timer = QTimer(self, interval=50, timeout=self._tick)

    def start(self, blinks, seconds):
        self.blinks, self.total, self.until = blinks, seconds, time.monotonic() + seconds
        g = QGuiApplication.primaryScreen().availableGeometry()
        self.move(g.center().x() - self.width() // 2, g.bottom() - self.height() - 40)
        self.show()
        self.raise_()
        self.timer.start()

    def stop(self):
        self.timer.stop()
        self.hide()

    def _tick(self):
        if time.monotonic() > self.until + 0.5:
            self.stop()
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect().adjusted(2, 2, -2, -2)
        p.setPen(QColor(T.WARN))
        p.setBrush(QColor(T.SURFACE))
        p.drawRoundedRect(r, 18, 18)
        p.setPen(QColor(T.TEXT))
        p.setFont(T.display_font(24, W.Black))
        words = {1: "once", 2: "twice"}.get(self.blinks, f"{self.blinks} times")
        p.drawText(QRect(r.left(), r.top() + 18, r.width(), 36), Qt.AlignmentFlag.AlignCenter, f"Blink {words} now")
        p.setPen(QColor(T.MUTED))
        p.setFont(T.body_font(13))
        p.drawText(QRect(r.left(), r.top() + 58, r.width(), 22), Qt.AlignmentFlag.AlignCenter,
                   "Sentra is checking it's really you at the screen.")
        left = max(0.0, self.until - time.monotonic()) / max(self.total, 0.1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(T.SURFACE_3))
        p.drawRoundedRect(r.left() + 30, r.bottom() - 22, r.width() - 60, 6, 3, 3)
        p.setBrush(QColor(T.WARN))
        p.drawRoundedRect(r.left() + 30, r.bottom() - 22, int((r.width() - 60) * left), 6, 3, 3)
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
        self.snooze_until = 0.0                       # monotonic
        self.present_until = None                     # monotonic end of presentation mode
        self.restarts = []                            # monotonic times of watchdog restarts
        self.scorer = None
        self.hidden_note_shown = False
        self.pin_purpose, self.pin_user = "verify", None
        self.question = None                          # what the yes / no page is asking
        self.approved_at = None                       # monotonic time an enrolled person OK'd a new profile
        self.glasses_pin = None                       # held only between enrolment and the glasses question
        self.look_from = "settings"
        self.reset_from = None                        # Forgot PIN: (purpose, user) of the PIN screen it came from
        self.win_check = None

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
            "question": QuestionPage(),
        }
        for page in self.p.values():
            self.stack.addWidget(page)
        self._wire()
        self.shield = Shield(self._snooze_shield)
        self.challenge = ChallengePrompt()
        self.guard_gaze = GuardGaze()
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
        p["welcome"].setup.connect(self._new_profile)
        p["welcome"].existing.connect(self._choose_existing)
        p["welcome"].back.connect(lambda: self.goto("settings"))
        p["profile"].back.connect(self._profile_back)
        p["profile"].proceed.connect(self._enrol)
        p["existing"].back.connect(lambda: self.goto("welcome"))
        p["existing"].chosen.connect(self._existing_chosen)
        p["pin"].back.connect(self._pin_back)
        p["pin"].submitted.connect(self._arm_with_pin)
        p["pin"].forgot.connect(self._forgot_pin)
        p["capture"].cancel.connect(self._cancel_capture)
        p["capture"].retry.connect(self._retry_capture)
        p["home"].start_stop.connect(self._start_stop)
        p["home"].lock_now.connect(lambda: self.engine and self.engine.lock_now())
        p["home"].pause.connect(lambda s: self.engine and self.engine.pause(s))
        p["home"].resume.connect(lambda: self.engine and self.engine.resume())
        p["home"].present.connect(self._set_presenting)
        p["settings"].switch_profile.connect(self._switch_profile)
        p["settings"].add_look.connect(self._add_look)
        p["settings"].delete_profile.connect(self._delete_profile)
        p["question"].yes.connect(lambda: self._answer(True))
        p["question"].no.connect(lambda: self._answer(False))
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
            page.load(self.cfg, rec.get("enrolled", "")[:10], autostart.is_enabled(), len(rec.get("looks", [])))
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
        if auth.store.recovered_from:
            self.tray.showMessage("Sentra", "Your profile file was damaged and has been set aside. "
                                  "Please enrol again.", QSystemTrayIcon.MessageIcon.Warning, 8000)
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

    def _choose_existing(self, approve=False):
        self.approving = approve
        self.p["existing"].set_mode(approve)
        self.p["existing"].set_users(self._users())
        self.goto("existing")

    def _new_profile(self):
        """Only the first profile can be made freely. After that an enrolled person must confirm
        (PIN + eyes + liveness) before anyone new is added, so a passer-by can't enrol themselves."""
        self.approved_at = None
        self._end_reset()
        if self.auth.store.db:
            self._choose_existing(approve=True)
        else:
            self.goto("profile")

    def _existing_chosen(self, user):
        if getattr(self, "approving", False):
            self._ask_pin("approve", user, "APPROVE NEW PROFILE")
        else:
            self._use_profile(user)

    def _approved(self):
        return not self.auth.store.db or (
            self.approved_at is not None and time.monotonic() - self.approved_at < APPROVAL_S)

    def _use_profile(self, user):
        if user != self.cfg.user:
            self._stop_guard()                        # guarding was for the previous profile
        self.cfg.user = user
        self.cfg.save()
        self._enter_home()

    def _switch_profile(self):
        """Nothing changes until another profile is picked or made, so Back returns to Settings
        (and guarding keeps running) if this was a misclick."""
        self.p["welcome"].set_has_users(bool(self.auth.store.db), can_go_back=self.cfg.user in self.auth.store.db)
        self.goto("welcome")

    def _enter_home(self):
        self.sidebar.set_status(self.state, self.cfg.user)
        self.goto("home")

    # ---------------- enrolment
    def _profile_back(self):
        if self.reset_from:
            purpose, user = self.reset_from
            self._end_reset()
            self._ask_pin(purpose, user)
        else:
            self.goto("welcome")

    def _enrol(self, name, pin):
        if self.reset_from:
            self._capture("reset", self.reset_from[1], pin)
            return
        if not self._approved():
            self.p["profile"].show_error("An enrolled person must approve a new profile first. "
                                         "Go back and choose 'Set up Sentra' again.")
            return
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
        self._ask_pin("verify", self.cfg.user)

    def _ask_pin(self, purpose, user, eyebrow=None):
        self.pin_purpose, self.pin_user = purpose, user
        self.p["pin"].prepare(user, eyebrow=eyebrow or PIN_EYEBROW.get(purpose, "START GUARDING"),
                              can_forget=purpose != "approve")
        self.goto("pin")

    # ---------------- forgot PIN
    def _forgot_pin(self):
        """The PIN can't be recovered (it's never stored), so the owner proves who they are with
        their Windows sign-in, then chooses a new PIN and enrols their eyes again."""
        user = self.pin_user or self.cfg.user
        if self.win_check is not None or not user:
            return
        wait = self.auth.store.wait_s(user)
        if wait > 0:
            self.p["pin"].fail(f"Too many failed tries. Wait {wait} s, then try again.")
            return
        self.p["pin"].busy(True)
        self.win_check = WindowsCheck(f"Sentra: confirm it's you to reset the PIN for {user}.",
                                      int(self.winId()))
        self.win_check.done.connect(lambda r, u=user, p=self.pin_purpose: self._windows_checked(r, u, p))
        self.win_check.start()

    def _windows_checked(self, result, user, purpose):
        self.win_check = None
        self.p["pin"].busy(False)
        if result == "verified":
            self.auth.grant_reset(user)
            self.reset_from = (purpose, user)
            self.p["profile"].set_reset(user)
            self.goto("profile")
        elif result == "failed":
            self.auth.store.log(event="pin_reset_failed", user=user, reason="windows sign-in not confirmed")
            self.auth.store.record_attempt(user, False)
            self.p["pin"].fail("Windows didn't confirm it's you, so the PIN can't be reset.")
        elif result == "unavailable":
            self.p["pin"].fail("Couldn't open the Windows sign-in check on this PC.")

    def _end_reset(self):
        self.reset_from = None
        self.p["profile"].set_reset(None)

    def _pin_back(self):
        self.goto(self._back_from(self.pin_purpose))

    def _add_look(self):
        """Second enrolled look (glasses on / off). Needs the camera, so guarding stops first;
        the owner then proves who they are (PIN + blinks + match) before the new look is taken."""
        if self.engine:
            self._stop_guard()
        self.look_from = "settings"
        self._ask_pin("add_look", self.cfg.user)

    def _delete_profile(self):
        self._ask("delete", "DELETE PROFILE", f"Delete {self.cfg.user}'s profile?",
                  "Sentra removes the eye template and every look for this profile. Guarding stops. "
                  "You'll confirm it's you first with your PIN and your eyes. This can't be undone.",
                  yes="Delete profile", no="Keep it", danger=True)

    def _arm_with_pin(self, pin):
        user = self.pin_user or self.cfg.user
        r = self.auth.check_pin(user, pin)            # a wrong PIN is caught here, before the camera
        if not r["ok"]:
            from periocular.session import pin_message
            self.p["pin"].fail(pin_message(r))
            return
        self._capture(self.pin_purpose, user, pin)

    # ---------------- yes / no questions
    def _ask(self, kind, eyebrow, title, sub, **kw):
        self.question = kind
        self.p["question"].ask(eyebrow, title, sub, **kw)
        self.goto("question")

    def _answer(self, yes):
        kind, self.question = self.question, None
        if kind == "glasses":
            user, pin = self.cfg.user, self.glasses_pin
            self.glasses_pin = None
            if yes and pin:
                self.look_from = "home"
                self._capture("add_look", user, pin)
            else:
                self._enter_home()
        elif kind == "delete":
            if yes:
                if self.engine:
                    self._stop_guard()
                self._ask_pin("revoke", self.cfg.user)
            else:
                self.goto("settings")

    def _capture(self, mode, user, pin):
        if self.engine:
            self._stop_guard()                        # the check needs the camera
        self.pending = (mode, user, pin)
        self.p["capture"].start(mode, user)
        self.goto("capture")
        session_mode = "verify" if mode == "approve" else mode     # approving is a plain check of that person
        self.worker = CaptureWorker(self.auth, session_mode, user, pin, camera=self.cfg.camera,
                                    gaze_check=self.cfg.gaze_check)
        self.worker.frame.connect(self.p["capture"].update_frame)
        self.worker.done.connect(self._capture_done)
        self.worker.start()

    def _cancel_capture(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            return                                    # _capture_done will navigate
        mode = self.pending[0] if getattr(self, "pending", None) else "verify"
        self.goto(self._back_from(mode))

    def _back_from(self, mode):
        if mode == "add_look":
            return self.look_from                     # settings, or home when straight after enrolment
        return BACK_PAGE.get(mode, "home")

    def _retry_capture(self):
        mode, user, pin = self.pending
        if mode in ("enrol", "reset"):
            self._capture(mode, user, pin)
        else:
            self._ask_pin(mode, user)

    def _capture_done(self, res):
        mode, user, pin = self.pending
        self.worker = None
        cap = self.p["capture"]
        reason = res.get("reason", "")
        if reason == "Cancelled":
            self.goto(self._back_from(mode))
            return
        if mode == "add_look" and res.get("ok"):
            cap.show_result(True, "Look added", f"Sentra now knows you {1 + res.get('looks', 1)} ways. "
                            "Start guarding from Home.")
            QTimer.singleShot(1800, lambda: self.goto(self._back_from("add_look")))
            return
        if mode == "enrol":
            if res.get("ok"):
                self.cfg.user = user
                self.cfg.save()
                self.approved_at = None               # one approval, one new profile
                self.glasses_pin = pin
                cap.show_result(True, f"Welcome, {user}", "Your profile is ready. One quick question next.")
                QTimer.singleShot(1400, lambda: self._ask(
                    "glasses", "ONE MORE THING", "Do you sometimes wear glasses?",
                    "Glasses change how your eyes look to the camera. If you wear them only some of the "
                    "time, Sentra can learn you both ways now: you'll confirm it's you, then put them on "
                    "or take them off. Takes about 30 seconds.",
                    yes="Yes, add that look", no="No, I don't"))
            else:
                cap.show_result(False, "Couldn't capture", reason)
            return
        if mode == "reset":
            if res.get("ok"):
                self._end_reset()
                if self.cfg.user in ("", user):
                    self.cfg.user = user
                    self.cfg.save()
                self.glasses_pin = pin
                cap.show_result(True, "New PIN set", f"Sentra knows your eyes again, {user}. One quick question next.")
                QTimer.singleShot(1400, lambda: self._ask(
                    "glasses", "ONE MORE THING", "Do you sometimes wear glasses?",
                    "Your extra looks were removed with the old PIN. If you wear glasses only some of the "
                    "time, Sentra can learn you both ways again now. Takes about 30 seconds.",
                    yes="Yes, add that look", no="No, I don't"))
            else:
                cap.show_result(False, "Couldn't set the new PIN", reason)
            return
        if mode == "approve" and res.get("ok"):
            self.approved_at = time.monotonic()
            cap.show_result(True, f"Approved by {user}", "Now set up the new profile.")
            QTimer.singleShot(1200, lambda: self.goto("profile"))
            return
        if mode == "revoke" and res.get("ok"):
            self._stop_guard()
            if self.cfg.user == user:
                self.cfg.user = ""
                self.cfg.save()
            cap.show_result(True, "Profile deleted", f"{user}'s eye template and looks are gone from this PC.")
            self.p["welcome"].set_has_users(bool(self.auth.store.db))
            QTimer.singleShot(1800, lambda: self.goto("welcome"))
            return
        score = res.get("score")
        if mode == "add_look" and not res.get("ok") and reason not in (
                "too many attempts", "liveness failed", "biometric mismatch"):
            cap.show_result(False, "Couldn't add the look", reason)
            return
        if res.get("ok") and mode == "verify":
            weak = score is not None and score < self.cfg.weak_match
            cap.show_result(True, "It's you", f"Match {score:.2f}. Guarding starts now." if not weak else
                            f"Match {score:.2f}, a weak match. In this light Sentra may not tell you apart "
                            "from someone who looks like you. More light on your face helps.")
            self._begin_guard(user, pin, score)
            if weak:
                self.auth.store.log(event="weak_match", user=user, score=round(score, 4))
                self.tray.showMessage("Sentra", "Weak match: the light is too dim to tell you apart from lookalikes "
                                      "such as family. Add light on your face, then start again.",
                                      QSystemTrayIcon.MessageIcon.Warning, 8000)
            QTimer.singleShot(3500 if weak else 1100, self._enter_home)
            return
        if reason == "too many attempts":
            detail = f"Too many failed tries. Wait {res.get('retry_in', 30)} s, then try again."
        elif reason == "liveness failed" and res.get("failed_step") == "gaze":
            detail = ("Sentra couldn't see your eyes follow the dot. Keep your head still, sit at your normal "
                      "distance and move only your eyes to each new spot.")
        elif reason == "liveness failed":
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
        if self.engine:                               # never two guards at once
            self._stop_guard()
        self.scorer = OwnerScorer.from_store(self.auth.store, user, pin, dim, window=self.cfg.window,
                                             min_window=self.cfg.min_window, max_age_s=self.cfg.score_max_age_s)
        del pin                                       # only the derived projection is kept
        self.auth.store.log(event="sentra_armed", user=user, score=round(score or 0, 4), dry_run=self.cfg.dry_run,
                            remote=winapi.is_remote_session())
        self.restarts = []
        self._spawn_engine()
        self.guard_since = time.monotonic()
        self.p["settings"].guarding = True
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
        self.scorer = None
        self.shield.dismiss()
        self.challenge.stop()
        self.guard_gaze.stop()
        self.present_until = None
        self.p["home"].set_presenting(None)
        self.p["settings"].guarding = False
        self.auth.store.log(event="sentra_stopped", user=self.cfg.user)
        self.guard_since = None
        self.p["home"].set_guarding(False, self.cfg.dry_run)
        self._set_state("off", None)
        self._refresh_tray()

    def _spawn_engine(self):
        from ..engine import Engine
        self.bridge = EngineBridge()
        self.bridge.event.connect(self._engine_event)
        self.engine = Engine(self.cfg, self.auth, self.scorer.clone(), self.cfg.user, self.bridge)
        self.engine.start()

    def _watchdog(self):
        """The UI never shows "guarding" for an engine that isn't working. A dead or silent
        engine locks Windows (fail safe) and is restarted at most 3 times in 10 minutes."""
        eng = self.engine
        if eng is None:
            return
        now = time.monotonic()
        dead = not eng.thread.is_alive()
        silent = eng.heartbeat_age(now) > self.cfg.watchdog_s
        if not (dead or silent):
            return
        why = "stopped" if dead else "stopped responding"
        self.restarts = [r for r in self.restarts if now - r < 600]
        if self.cfg.dry_run:
            locked = "test mode, not locked"
        else:
            locked = "locked" if winapi.lock_workstation() else "lock failed"
        eng.stop_evt.set()
        eng.cam.stop(wait=0.2)
        if len(self.restarts) < 3:
            self.restarts.append(now)
            self.auth.store.log(event="engine_fault", user=self.cfg.user, why=why, action=f"restarted, {locked}",
                                detail=(eng.error or "")[-300:])
            self.tray.showMessage("Sentra", f"The guard {why}. Windows was {locked}; guarding restarts.",
                                  QSystemTrayIcon.MessageIcon.Warning, 6000)
            self._spawn_engine()
            self._set_state("checking", None)
            return
        self.auth.store.log(event="engine_fault", user=self.cfg.user, why=why, action=f"gave up, {locked}",
                            detail=(eng.error or "")[-300:])
        self.engine = eng                              # so _stop_guard tidies up
        self._stop_guard()
        self._set_state("fault", None)
        self.tray.showMessage("Sentra stopped guarding", "The guard kept failing. Your screen is NOT protected. "
                              "Restart Sentra to try again.", QSystemTrayIcon.MessageIcon.Critical, 10000)

    def _set_presenting(self, seconds):
        if not self.engine:
            return
        if seconds <= 0:
            if self.present_until is not None:
                self.auth.store.log(event="presentation", user=self.cfg.user, on=False)
            self.present_until = None
            self.p["home"].set_presenting(None)
            if self.engine.monitor.shield and self.cfg.shield_enabled:
                self.shield.present()
        else:
            self.present_until = time.monotonic() + seconds
            self.auth.store.log(event="presentation", user=self.cfg.user, on=True, minutes=seconds // 60)
            self.p["home"].set_presenting(seconds // 60)
            if self.shield.mode == "onlooker":
                self.shield.dismiss()
        self._refresh_tray()

    @property
    def presenting(self):
        return self.present_until is not None and time.monotonic() < self.present_until

    def _shield_allowed(self):
        return self.cfg.shield_enabled and time.monotonic() >= self.snooze_until and not self.presenting

    def _engine_event(self, kind, payload):
        if self.engine is None or self.sender() is not self.engine.on_event:
            return                                     # a late event from a stopped or replaced engine
        if kind == "state":
            self.engine_info = payload
            self._set_state(payload["state"], payload["score"])
            if payload["state"] != "challenge":
                self.challenge.stop()
                self.guard_gaze.stop()
            if payload["state"] in ("lock_failed",) and not (self.shield.shown and self.shield.mode == "cover"):
                self.shield.present("cover")
            elif payload["state"] not in ("lock_failed", "locking") and self.shield.mode == "cover" and self.shield.shown:
                self.shield.dismiss()
        elif kind == "shield_on":
            if self._shield_allowed():
                self.shield.present("onlooker")
        elif kind == "shield_off":
            if self.shield.mode == "onlooker":
                self.shield.dismiss()
        elif kind == "cover_off":
            self.shield.dismiss()
        elif kind == "lock_failed":
            self.shield.present("cover")
            self.tray.showMessage("Sentra", "Windows didn't lock. The screen is covered while Sentra tries again.",
                                  QSystemTrayIcon.MessageIcon.Critical, 6000)
        elif kind == "challenge":
            self.challenge.start(payload["blinks"], payload["seconds"])
        elif kind == "gaze_challenge":
            self.challenge.stop()
            self.guard_gaze.begin(payload)
        elif kind == "challenge_done":
            self.challenge.stop()
            self.guard_gaze.stop()
        elif kind == "fault":
            self._watchdog()
        elif kind == "notice":
            self.tray.showMessage("Sentra", payload, tray_icon(self.state), 4000)
        elif kind == "error":
            self.tray.showMessage("Sentra", payload, QSystemTrayIcon.MessageIcon.Warning, 5000)

    def _set_state(self, state, score):
        changed = state != self.state
        self.state = state
        self.p["home"].set_state(state, score, self.cfg, getattr(self, "engine_info", None) if self.engine else None)
        self.sidebar.set_status(state, self.cfg.user)
        self.root.set_tint(T.STATE_COLORS.get(state, T.ACCENT) if state not in ("off", "locked", "paused") else T.ACCENT)
        if changed:
            self._refresh_tray()

    def _snooze_shield(self):
        self.snooze_until = time.monotonic() + self.cfg.shield_snooze_s
        self.shield.dismiss()

    def _tick(self):
        home = self.p["home"]
        self._watchdog()
        if self.present_until is not None and not self.presenting:
            self._set_presenting(0)                   # presentation mode ran out
        elif self.present_until is not None:
            home.set_presenting(int((self.present_until - time.monotonic()) // 60) + 1)
        if self.engine:
            home.set_preview(self.engine.preview, T.STATE_COLORS.get(self.state, T.ACCENT))
            s = int(time.monotonic() - self.guard_since)
            home.uptime.set(f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}", "")
            if self.engine.monitor.shield and not self.shield.isVisible() and self._shield_allowed():
                self.shield.present("onlooker")       # onlooker still there after a snooze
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
        self.t_present = m.addAction("Presentation mode (30 min)", self._tray_present)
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
        self.t_present.setVisible(on)
        self.t_present.setText("End presentation mode" if self.present_until else "Presentation mode (30 min)")

    def _tray_present(self):
        self._set_presenting(0 if self.present_until else 30 * 60)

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
