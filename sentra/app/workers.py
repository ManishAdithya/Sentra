"""Background threads: model loading and camera capture for enrolment / confirmation."""
import time

import cv2
from PySide6.QtCore import QObject, QThread, Signal

from .. import paths
from . import widgets


def open_camera(index):
    from ..camera import open_capture
    return open_capture(index)


class ModelLoader(QThread):
    loaded = Signal(object)
    failed = Signal(str)

    def run(self):
        try:
            paths.ensure_dirs()
            import periocular.models as pm
            pm.MODEL_DIR = paths.MODELS
            from periocular.system import Embedder, PeriocularAuth, TemplateStore
            auth = PeriocularAuth(embedder=Embedder(model_dir=paths.MODELS), store=TemplateStore(paths.TEMPLATES))
            self.loaded.emit(auth)
        except Exception as e:                                  # surfaced on the splash screen
            self.failed.emit(f"{type(e).__name__}: {e}")


LIVE_PHASES = ("capture", "gaze", "switch", "capture2")


class CaptureWorker(QThread):
    """Runs the console's Session (enrol or verify-with-blink-challenge) against the webcam.
    frame(QImage, info) streams the view; done(result) ends it."""
    frame = Signal(object, dict)
    done = Signal(dict)

    def __init__(self, auth, mode, user, pin, camera=0, timeout_s=60, gaze_check=True):
        super().__init__()
        self.auth, self.mode, self.user, self.pin = auth, mode, user, pin
        self.gaze_check = gaze_check
        self.camera, self.timeout_s = camera, timeout_s
        self._stop = False

    def cancel(self):
        self._stop = True

    def run(self):
        from periocular.session import Session
        sess = Session(self.auth, gaze_check=self.gaze_check)
        err = sess.start(self.mode, self.user, self.pin)
        if err:
            sess.close()
            self.done.emit({"ok": False, "reason": err})
            return
        cap = open_camera(self.camera)
        result = None
        try:
            t_end = time.time() + self.timeout_s
            while not self._stop and time.time() < t_end:
                ok, bgr = cap.read()
                if not ok:
                    result = {"ok": False, "reason": "Camera not available. Is another app using it?"}
                    break
                # every live step reads frames: the blinks, the dot, and for "add a look" the
                # glasses change and the new capture
                out = sess.process(bgr) if sess.phase in LIVE_PHASES else {"phase": sess.phase}
                self.frame.emit(widgets.bgr_to_qimage(bgr), out)
                if sess.phase == "compute":
                    self.frame.emit(widgets.bgr_to_qimage(bgr), {**out, "phase": "compute"})
                    result = sess.compute()
                    break
                if sess.phase == "done":
                    result = sess.result
                    break
            if result is None:
                result = {"ok": False, "reason": "Cancelled" if self._stop else "Timed out. Try again in better light."}
        except Exception as e:
            result = {"ok": False, "reason": f"{type(e).__name__}: {e}"}
        finally:
            cap.release()
            sess.close()
        result.setdefault("kind", self.mode)
        self.done.emit(result)


class CameraScan(QThread):
    """Which camera indices open and give a picture (Settings > Find cameras)."""
    found = Signal(list)

    def run(self):
        from ..camera import list_cameras
        try:
            self.found.emit(list_cameras(5))
        except Exception:
            self.found.emit([])


class EngineBridge(QObject):
    """Engine callbacks arrive on the engine thread; re-emit them as a queued Qt signal."""
    event = Signal(str, object)

    def __call__(self, kind, payload):
        self.event.emit(kind, payload)


class WindowsCheck(QThread):
    """Forgot PIN: the Windows sign-in check (Hello, or the Windows password box) off the UI
    thread. done(result): "verified", "failed", "cancelled" or "unavailable"."""
    done = Signal(str)

    def __init__(self, message, hwnd=None):
        super().__init__()
        self.message, self.hwnd = message, hwnd

    def run(self):
        from ..winverify import verify_owner
        try:
            r = verify_owner(self.message, self.hwnd)
        except Exception:
            r = "unavailable"
        self.done.emit(r)
