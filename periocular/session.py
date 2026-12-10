"""Real-time capture session shared by the web console: per-frame landmarks, quality checks,
liveness challenge and frame collection for enrol / verify / revoke."""
import base64
import threading
import time

import cv2
import numpy as np

from .detect import L_EYE, R_EYE, Landmarker, eye_aspect_ratio, eye_centers, gaze, periocular_crop
from .liveness import BlinkChallenge, BlinkCounter, GazeChallenge

R_EYE_RING = [33, 7, 163, 144, 145, 153, 154, 155, 133, 173, 157, 158, 159, 160, 161, 246]
L_EYE_RING = [362, 382, 381, 380, 374, 373, 390, 249, 263, 466, 388, 387, 386, 385, 384, 398]
R_BROW = [70, 63, 105, 66, 107, 55, 65, 52, 53, 46]
L_BROW = [300, 293, 334, 296, 336, 285, 295, 282, 283, 276]
FACE_OVAL = [10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377, 152,
             148, 176, 149, 150, 136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109]
IRIS_R, IRIS_L = [468, 469, 470, 471, 472], [473, 474, 475, 476, 477]

ENROL_FRAMES, VERIFY_FRAMES, MIN_IOD, CHALLENGE_S = 20, 10, 55, 5.0
# "add a look": after the verification the person has SWITCH_S to put glasses on (or off), then the new
# look is captured. Between the two the face must never be lost for long or jump: a different person
# can't take the seat and enrol their own eyes.
SWITCH_S, MAX_GAP_S, MAX_JUMP_IOD = 6.0, 2.0, 0.6
GAZE_LEAD_S = 1.5                     # "get ready": the first dot shows this long before measuring


def pin_message(r):
    """Words for a failed check_pin (also used by the app's PIN screen)."""
    if r["reason"] == "too many attempts" or r.get("retry_in"):
        return f"Wrong PIN. Too many tries: wait {r['retry_in']} s before trying again."             if r["reason"] == "wrong PIN" else f"Too many tries. Wait {r['retry_in']} s before trying again."
    return "Wrong PIN. Try again." if r["reason"] == "wrong PIN" else r["reason"]


class Session:
    def __init__(self, auth, gaze_check=False):
        """gaze_check: after the blinks, ask the eyes to follow a moving dot (needs a screen that
        draws out["dot"]; the desktop app does, the web console doesn't yet)."""
        self.auth = auth
        self.gaze_check = gaze_check
        self.lm = Landmarker(video=True)
        self.t0 = time.time()
        self.last_ts = -1
        self.blinks = BlinkCounter()
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.mode, self.phase, self.user, self.pin = None, "idle", None, None
        self.frames, self.last_cap, self.challenge, self.result = [], 0.0, None, None
        self.started = 0.0
        self.frames2, self.switch_t, self.anchor = [], None, None
        self.gaze_ch, self.failed_step = None, None

    # ---------- commands ----------
    def start(self, mode, user, pin):
        user = (user or "").strip()
        if not user or len(user) > 32:
            return "Enter a username (1-32 characters)"
        if len(pin or "") < 4:
            return "PIN must be at least 4 characters"
        if mode == "enrol" and self.auth.exists(user):
            self.auth.store.log(event="enrol_refused", user=user, reason="username already enrolled")
            return f"'{user}' is already enrolled. Revoke it first (requires verification)."
        if mode in ("verify", "revoke", "add_look", "reset") and not self.auth.exists(user):
            return f"'{user}' is not enrolled"
        if mode in ("verify", "revoke", "add_look") and hasattr(self.auth, "check_pin"):
            r = self.auth.check_pin(user, pin)             # say so now, not after the camera step
            if not r["ok"]:
                return pin_message(r)
        self.reset()
        self.mode, self.user, self.pin, self.phase, self.started = mode, user, pin, "capture", time.time()
        if mode not in ("enrol", "reset"):
            self.challenge = BlinkChallenge(window_s=CHALLENGE_S)
        return None

    def cancel(self):
        self.reset()

    # ---------- per frame ----------
    def process(self, bgr):
        ts = int((time.time() - self.t0) * 1000)
        ts = max(ts, self.last_ts + 1)
        self.last_ts = ts
        h, w = bgr.shape[:2]
        pts = self.lm(bgr, ts)
        now = time.time()
        out = {"w": w, "h": h, "face": pts is not None, "phase": self.phase, "mode": self.mode, "user": self.user}
        if pts is None:
            out["hint"] = "No face detected"
            if self.phase in ("switch", "capture2") and self.anchor and now - self.anchor[2] > MAX_GAP_S:
                return self._lost(out, now)
            if self.phase == "gaze":
                out["dot"] = self.gaze_ch.position(now)
                st = self.gaze_ch.update(None, now)
                if st != "running":
                    self._after_gaze(st, now)
            if self.challenge and self.phase == "capture" and self.challenge.status(now) != "running":
                self._after_blinks(self.challenge.status(now), now, out)
            return self._progress(out, now)
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        ear = float(eye_aspect_ratio(pts))
        self.blinks.update(ear)
        r, l = eye_centers(pts)
        iod = float(np.linalg.norm(l - r))
        base = self.blinks.open_ear
        eyes_open = base is None or ear > 0.8 * base
        close_enough = iod >= MIN_IOD
        good = eyes_open and close_enough
        crop = periocular_crop(gray, pts)
        if self.phase in ("switch", "capture2") and not self._same_person(r, l, iod, now):
            return self._lost(out, now)
        n = lambda idx: (pts[idx] / [w, h]).round(4).tolist()
        c = (r + l) / 2
        ang = np.arctan2(l[1] - r[1], l[0] - r[0])
        u, v = np.array([np.cos(ang), np.sin(ang)]), np.array([-np.sin(ang), np.cos(ang)])
        cc = c - 0.1 * iod * v
        box = [cc + sx * 1.1 * iod * u + sy * 0.46 * iod * v for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        out.update({
            "eyes": [n(R_EYE_RING), n(L_EYE_RING)], "brows": [n(R_BROW), n(L_BROW)], "oval": n(FACE_OVAL),
            "iris": [n(IRIS_R), n(IRIS_L)] if len(pts) >= 478 else [],
            "box": (np.array(box) / [w, h]).round(4).tolist(),
            "ear": round(ear, 4), "open_ear": round(base, 4) if base else None, "blinks": self.blinks.blinks,
            "iod": round(iod, 1), "quality": {"eyes_open": eyes_open, "distance": close_enough},
            "crop": "data:image/jpeg;base64," + base64.b64encode(cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 80])[1]).decode(),
        })
        if not close_enough:
            out["hint"] = "Move closer to the camera"
        elif not eyes_open and self.phase == "capture" and self.mode in ("enrol", "reset"):
            out["hint"] = "Keep your eyes open"
        if self.phase == "capture":
            if self.mode in ("enrol", "reset"):
                if good and now - self.last_cap > 0.12:
                    self.frames.append(crop); self.last_cap = now
                if len(self.frames) >= ENROL_FRAMES:
                    self.phase = "compute"
            else:
                st = self.challenge.update(ear, now)
                if good and len(self.frames) < VERIFY_FRAMES and now - self.last_cap > 0.15:
                    self.frames.append(crop); self.last_cap = now
                if st != "running":
                    self._after_blinks(st, now, out)
                if self.mode == "add_look":
                    self.anchor = ((r + l) / 2, iod, now)
        elif self.phase == "gaze":
            out["dot"] = self.gaze_ch.position(now)
            st = self.gaze_ch.update(gaze(pts), now)
            if self.mode == "add_look":
                self.anchor = ((r + l) / 2, iod, now)
            if st != "running":
                self._after_gaze(st, now)
        elif self.phase == "switch":
            out["hint"] = "Now put your glasses on, or take them off"
            out["switch_remaining"] = max(0.0, SWITCH_S - (now - self.switch_t))
            if now - self.switch_t >= SWITCH_S:
                self.phase = "capture2"
        elif self.phase == "capture2":
            if good and now - self.last_cap > 0.12:
                self.frames2.append(crop); self.last_cap = now
            if len(self.frames2) >= ENROL_FRAMES:
                self.phase = "compute"
        return self._progress(out, now)

    def _after_blinks(self, status, now, out):
        """The blink challenge is over: on a pass, the gaze challenge comes next (if enabled)."""
        self.live = status == "pass"
        if not self.live:
            self.failed_step = "blink"
        if self.live and self.gaze_check and len(self.frames) >= 3:
            self.phase, self.gaze_ch = "gaze", GazeChallenge(lead=GAZE_LEAD_S)
            self.gaze_ch.start(now)
            out["dot"] = self.gaze_ch.position(now)
        else:
            self._after_liveness(now)

    def _after_gaze(self, status, now):
        self.live = status == "pass"
        if not self.live:
            self.failed_step = "gaze"
        self._after_liveness(now)

    def _after_liveness(self, now):
        """Blink (and gaze) checks are over: score the frames, or for 'add a look' go on to step 2."""
        self.phase = "compute" if len(self.frames) >= 3 else "fail_frames"
        if self.mode == "add_look" and self.live and len(self.frames) >= 3:
            self.phase, self.switch_t = "switch", now

    def _same_person(self, r, l, iod, now):
        """The face seen now continues the one that was just verified: never lost for more than
        MAX_GAP_S, no jump in position and no sudden change of size."""
        if self.anchor is None:
            return False
        mid, iod0, t0 = self.anchor
        ok = (now - t0 <= MAX_GAP_S and float(np.linalg.norm((r + l) / 2 - mid)) <= MAX_JUMP_IOD * iod0
              and 0.75 <= iod / iod0 <= 1.33)
        if ok:
            self.anchor = ((r + l) / 2, iod, now)
        return ok

    def _lost(self, out, now):
        self.result = {"kind": self.mode, "ok": False, "user": self.user,
                       "reason": "Lost track of you between the two steps. Stay in view and try again."}
        self.phase = "done"
        out["phase"] = "done"
        return out

    def _progress(self, out, now):
        out["phase"] = self.phase
        if self.mode in ("enrol", "reset"):
            out["progress"] = min(1.0, len(self.frames) / ENROL_FRAMES)
        elif self.phase in ("switch", "capture2", "compute") and self.mode == "add_look":
            out["progress"] = min(1.0, len(self.frames2) / ENROL_FRAMES)
        elif self.challenge:
            c = self.challenge
            out["challenge"] = {"required": c.required, "seen": c.counter.blinks,
                                "remaining": max(0.0, c.window_s - (now - (c.t0 or now))), "window": c.window_s}
            out["progress"] = min(1.0, len(self.frames) / VERIFY_FRAMES)
        if self.phase == "gaze" and self.gaze_ch is not None:
            g = self.gaze_ch
            out["gaze"] = {"remaining": max(0.0, g.seconds - max(0.0, now - (g.t0 or now))), "window": g.seconds,
                           "ready": g.ready(now)}
        if self.phase == "fail_frames":
            self.result = {"kind": self.mode, "ok": False, "user": self.user,
                           "reason": "Not enough clear frames - face the camera and try again"}
            self.phase = "done"
        return out

    # ---------- heavy step (run in a worker thread) ----------
    def compute(self):
        mode, user, pin, frames = self.mode, self.user, self.pin, list(self.frames)
        emb = self.auth.emb(frames)
        if mode in ("enrol", "reset"):
            try:
                v = self.auth.enrol(user, pin, emb) if mode == "enrol" else self.auth.reset_pin(user, pin, emb)
                rec = self.auth.store.db[user]
                res = {"ok": True, "reason": f"Template v{v} issued", "version": v,
                       "template": rec["template"], "salt": rec["salt"], "bits": rec["bits"]}
            except PermissionError as e:
                res = {"ok": False, "reason": str(e)}
        elif mode == "add_look":
            r = self.auth.add_look(user, pin, emb, self.auth.emb(list(self.frames2)), live=self.live)
            res = {"ok": bool(r.get("added")), "reason": r["reason"], "score": r.get("score"),
                   "looks": r.get("looks"), "live": self.live, "new_look_score": r.get("new_look_score"),
                   "blinks": self.challenge.counter.blinks, "required": self.challenge.required}
        else:
            live = self.live
            r = self.auth.revoke(user, pin, emb, live=live) if mode == "revoke" else self.auth.verify(user, pin, emb, live=live)
            res = {"ok": bool(r.get("revoked", r["accepted"])), "reason": r["reason"], "score": r.get("score"),
                   "threshold": r.get("threshold"), "probe": r.get("probe"), "template": r.get("template"),
                   "bits": r.get("bits"), "live": live}
            if self.challenge:
                res.update(blinks=self.challenge.counter.blinks, required=self.challenge.required)
        res.update(kind=mode, user=user, frames=len(frames), failed_step=self.failed_step,
                   gaze_score=None if self.gaze_ch is None else self.gaze_ch.score)
        self.result = res
        self.phase = "done"
        return res

    def close(self):
        self.lm.close()
