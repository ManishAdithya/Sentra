"""Arming: the owner proves who they are once (username + PIN + blink challenge + periocular
match), reusing the console's verification Session. On success we keep only the derived
BioHash projection for continuous scoring; the PIN is dropped."""
import threading
import time

import cv2

from periocular.session import Session

from . import winapi

WIN = "Sentra - arm"


def arm(auth, user, pin, camera=0, timeout_s=40):
    """Blocking. Opens a small camera window, runs the blink challenge and verifies.
    Returns the verification result dict (ok, reason, score, ...)."""
    if not auth.exists(user):
        return {"ok": False, "reason": f"'{user}' is not enrolled. Enrol first with: python server.py"}
    sess = Session(auth)
    err = sess.start("verify", user, pin)
    if err:
        sess.close()
        return {"ok": False, "reason": err}

    cap = cv2.VideoCapture(camera, cv2.CAP_DSHOW if winapi.IS_WINDOWS else cv2.CAP_ANY)
    worker, t_end = None, time.time() + timeout_s
    try:
        while time.time() < t_end:
            ok, frame = cap.read()
            if not ok:
                return {"ok": False, "reason": "Camera not available"}
            # process the raw frame (the web console enrols unmirrored frames); mirror only the view
            out = sess.process(frame) if sess.phase == "capture" else {"phase": sess.phase}
            if sess.phase == "compute" and worker is None:
                worker = threading.Thread(target=sess.compute, daemon=True)
                worker.start()
            if sess.phase == "done":
                return sess.result
            view = cv2.flip(frame, 1)
            _draw(view, out, sess)
            cv2.imshow(WIN, view)
            if cv2.waitKey(1) & 0xFF in (27, ord("q")):
                return {"ok": False, "reason": "Cancelled"}
        return {"ok": False, "reason": "Timed out"}
    finally:
        cap.release()
        cv2.destroyWindow(WIN)
        cv2.waitKey(1)
        sess.close()


def _draw(frame, out, sess):
    ch = out.get("challenge")
    if sess.phase == "compute":
        lines = ["Checking..."]
    elif ch:
        lines = [f"Blink exactly {ch['required']} time(s)",
                 f"seen {ch['seen']}   {ch['remaining']:.1f}s left"]
    else:
        lines = ["Look at the camera"]
    if out.get("hint"):
        lines.append(out["hint"])
    for i, s in enumerate(lines):
        cv2.putText(frame, s, (12, 32 + 30 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 4)
        cv2.putText(frame, s, (12, 32 + 30 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
