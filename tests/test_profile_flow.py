"""App flows around profiles: approval before a new profile, the glasses question after enrolment,
and deleting a profile. Drives the real window offscreen; no camera, no models."""
import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
QtWidgets = pytest.importorskip("PySide6.QtWidgets")


class FakeStore:
    def __init__(self, users):
        self.db = {u: {"enrolled": "2026-12-01 10:00:00"} for u in users}

    def wait_s(self, user):
        return 0

    def log(self, **kw):
        pass


class FakeAuth:
    def __init__(self, users):
        self.store = FakeStore(users)

    def exists(self, u):
        return u in self.store.db

    def check_pin(self, user, pin):
        return {"ok": pin != "000000", "reason": "ok" if pin != "000000" else "wrong PIN"}


@pytest.fixture
def win(monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from sentra.app import window as wmod
    from sentra.config import Config
    monkeypatch.setattr(wmod.ModelLoader, "start", lambda self: None)
    monkeypatch.setattr(Config, "save", lambda self: None)              # never touch the real config
    w = wmod.MainWindow(dry_run=True)
    w.tray.hide()
    w.captures = []
    monkeypatch.setattr(w, "_capture", lambda mode, user, pin: (w.captures.append((mode, user, pin)),
                                                                setattr(w, "pending", (mode, user, pin))))
    monkeypatch.setattr(wmod.QTimer, "singleShot", staticmethod(lambda ms, fn: fn()))
    yield w
    w.p["capture"].gaze_dot.close()
    w.close()
    app.processEvents()


def page(w):
    return next(k for k, v in w.p.items() if v is w.stack.currentWidget())


def test_first_profile_needs_no_approval(win):
    win.auth = FakeAuth([])
    win._new_profile()
    assert page(win) == "profile"
    win._enrol("ana", "482915")
    assert win.captures == [("enrol", "ana", "482915")]


def test_new_profile_needs_an_enrolled_person_to_approve(win):
    win.auth = FakeAuth(["ana"])
    win._new_profile()
    assert page(win) == "existing"
    win._enrol("eve", "482915")                                        # skipping the approval
    assert win.captures == []
    win._existing_chosen("ana")
    assert page(win) == "pin" and win.pin_purpose == "approve"
    win._arm_with_pin("111111")
    assert win.captures == [("approve", "ana", "111111")]
    win._capture_done({"ok": False, "reason": "biometric mismatch", "score": 0.5})
    win._enrol("eve", "482915")                                        # a failed approval doesn't count
    assert len(win.captures) == 1
    win._capture_done({"ok": True, "reason": "ok", "score": 0.9})
    assert page(win) == "profile"
    win._enrol("eve", "482915")
    assert win.captures[-1] == ("enrol", "eve", "482915")
    win.auth.store.db["eve"] = {}
    win._capture_done({"ok": True, "reason": "Template v1 issued"})
    assert win.approved_at is None                                     # one approval, one profile


def test_glasses_question_after_enrolment(win):
    win.auth = FakeAuth([])
    win._new_profile()
    win._enrol("ana", "482915")
    win._capture_done({"ok": True, "reason": "Template v1 issued"})
    assert page(win) == "question" and win.question == "glasses"
    win._answer(True)
    assert win.captures[-1] == ("add_look", "ana", "482915") and win.glasses_pin is None
    win._capture_done({"ok": True, "looks": 1})
    assert page(win) == "home"


def test_no_glasses_goes_home(win):
    win.auth = FakeAuth([])
    win._enrol("ana", "482915")
    win._capture_done({"ok": True, "reason": "Template v1 issued"})
    win._answer(False)
    assert page(win) == "home" and win.captures == [("enrol", "ana", "482915")]


def test_delete_profile_needs_the_owner(win):
    win.auth = FakeAuth(["ana"])
    win.cfg.user = "ana"
    win._delete_profile()
    assert page(win) == "question"
    win._answer(False)
    assert page(win) == "settings" and win.captures == []
    win._delete_profile()
    win._answer(True)
    assert page(win) == "pin" and win.pin_purpose == "revoke"
    win._arm_with_pin("482915")
    assert win.captures == [("revoke", "ana", "482915")]
    win._capture_done({"ok": False, "reason": "biometric mismatch", "score": 0.5})
    assert win.cfg.user == "ana"
    win.auth.store.db.pop("ana")                                       # what auth.revoke does on success
    win._capture_done({"ok": True, "reason": "ok", "score": 0.9})
    assert win.cfg.user == "" and page(win) == "welcome"


def test_switch_profile_misclick_goes_back(win):
    win.auth = FakeAuth(["ana", "bob"])
    win.cfg.user = "ana"
    win.engine = object()                                              # pretend guarding is on
    stopped = []
    win._stop_guard = lambda: (stopped.append(1), setattr(win, "engine", None))
    win._switch_profile()
    assert page(win) == "welcome" and win.p["welcome"].back_btn.isVisibleTo(win.p["welcome"])
    assert not stopped                                                 # a misclick doesn't stop guarding
    win.p["welcome"].back.emit()
    assert page(win) == "settings" and win.cfg.user == "ana"
    win._switch_profile()
    win._choose_existing()
    win._existing_chosen("bob")
    assert win.cfg.user == "bob" and stopped                           # a real switch does


def test_dot_overlay_cancel_button(win):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtCore import QEvent
    dot = win.p["capture"].gaze_dot
    hits = []
    dot.on_cancel = lambda: hits.append(1)
    dot.resize(1200, 800)
    c = dot._cancel_rect().center()
    ev = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(c), QPointF(c), Qt.MouseButton.LeftButton,
                     Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    dot.mousePressEvent(ev)
    assert hits == [1]


def test_wrong_pin_is_caught_on_the_pin_screen(win):
    win.auth = FakeAuth(["ana"])
    win.cfg.user = "ana"
    win._start_stop()
    win._arm_with_pin("000000")
    assert page(win) == "pin" and win.captures == [] and "Wrong PIN" in win.p["pin"].error.text()


def test_weak_start_match_warns_about_lookalikes(win):
    win.auth = FakeAuth(["ana"])
    win.auth.store.logged = []
    win.auth.store.log = lambda **kw: win.auth.store.logged.append(kw)
    win.cfg.user = "ana"
    win._begin_guard = lambda user, pin, score: None
    msgs = []
    win.tray.showMessage = lambda *a: msgs.append(a[1])
    win._start_stop()
    win._arm_with_pin("482915")
    win._capture_done({"ok": True, "reason": "ok", "score": 0.72})
    assert msgs and "lookalikes" in msgs[0]
    assert win.auth.store.logged[-1]["event"] == "weak_match"
    msgs.clear()
    win._start_stop()
    win._arm_with_pin("482915")
    win._capture_done({"ok": True, "reason": "ok", "score": 0.91})
    assert msgs == []


def test_strict_raises_the_owner_bar_too(win):
    s = win.p["settings"]
    win.cfg.user = "ana"
    s.cfg = win.cfg
    s._sens(2)
    assert win.cfg.owner_threshold == 0.76 and win.cfg.stranger_threshold == 0.72
    s._sens(1)
    assert win.cfg.owner_threshold == 0.69 and win.cfg.stranger_threshold == 0.66


class FakeCheck:
    """Stands in for the Windows sign-in check; the test decides the answer."""
    made = []

    def __init__(self, message, hwnd=None):
        from PySide6.QtCore import QObject, Signal

        class Bridge(QObject):
            done = Signal(str)
        self.bridge = Bridge()
        self.done = self.bridge.done
        FakeCheck.made.append(self)

    def start(self):
        pass


def forgot_setup(win, monkeypatch):
    from sentra.app import window as wmod
    FakeCheck.made = []
    monkeypatch.setattr(wmod, "WindowsCheck", FakeCheck)
    win.auth = FakeAuth(["ana"])
    st = win.auth.store
    st.logged, st.fails = [], []
    st.log = lambda **kw: st.logged.append(kw)
    st.record_attempt = lambda user, ok: st.fails.append((user, ok))
    win.auth.grants = []
    win.auth.grant_reset = lambda user: win.auth.grants.append(user)
    win.cfg.user = "ana"
    win._start_stop()
    assert page(win) == "pin" and win.p["pin"].forgot_btn.isVisibleTo(win.p["pin"])
    win.p["pin"].forgot.emit()
    assert len(FakeCheck.made) == 1


def test_forgot_pin_after_windows_says_yes(win, monkeypatch):
    forgot_setup(win, monkeypatch)
    FakeCheck.made[0].done.emit("verified")
    assert win.auth.grants == ["ana"] and page(win) == "profile"
    prof = win.p["profile"]
    assert prof.name.text() == "ana" and prof.name.isReadOnly()
    win._enrol("ana", "482915")
    assert win.captures[-1] == ("reset", "ana", "482915")
    win._capture_done({"ok": True, "reason": "Template v2 issued"})
    assert page(win) == "question" and win.question == "glasses"
    assert win.reset_from is None and not prof.name.isReadOnly()      # back to normal for new profiles


def test_forgot_pin_when_windows_says_no(win, monkeypatch):
    forgot_setup(win, monkeypatch)
    FakeCheck.made[0].done.emit("failed")
    assert page(win) == "pin" and win.captures == [] and win.auth.grants == []
    assert win.auth.store.fails == [("ana", False)]
    assert "Windows didn't confirm" in win.p["pin"].error.text()


def test_forgot_pin_cancelled_or_back(win, monkeypatch):
    forgot_setup(win, monkeypatch)
    FakeCheck.made[0].done.emit("cancelled")
    assert page(win) == "pin" and win.auth.grants == [] and win.auth.store.fails == []
    win.p["pin"].forgot.emit()
    FakeCheck.made[1].done.emit("verified")
    win.p["profile"].back.emit()                                       # changed their mind
    assert page(win) == "pin" and win.pin_purpose == "verify" and win.reset_from is None


def test_no_forgot_link_when_approving(win):
    win.auth = FakeAuth(["ana"])
    win._new_profile()
    win._existing_chosen("ana")
    assert page(win) == "pin" and not win.p["pin"].forgot_btn.isVisibleTo(win.p["pin"])
