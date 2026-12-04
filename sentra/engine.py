"""Camera loop: frames -> faces -> owner score -> PresenceMonitor -> actions.

Runs in a background thread. While Windows is locked the camera is released; when the user
unlocks (with Windows' own PIN / Hello), monitoring resumes with a fresh grace period.
"""
import os
import queue
from collections import deque
import threading
import time

import cv2
import numpy as np

from periocular.detect import Landmarker, eye_aspect_ratio, eye_centers, periocular_crop

from . import winapi
from .monitor import Observation, PresenceMonitor, State


TRACE_HEADER = "time,state,primary,score,onlookers,pitch,yaw,seat_sim,skin,eye_match,eyes_visible,actions"


def _iod(pts):
    r, l = eye_centers(pts)
    return float(np.linalg.norm(l - r))


class Engine:
    def __init__(self, cfg, auth, scorer, user, on_event):
        self.cfg, self.auth, self.scorer, self.user = cfg, auth, scorer, user
        self.on_event = on_event              # callback(kind, payload) -> UI thread queue
        self.monitor = PresenceMonitor(cfg, time.time())
        self.lm = Landmarker(video=True, num_faces=cfg.max_faces, head_pose=True)
        self.t0, self.last_ts = time.time(), -1
        self.open_ear = []                    # recent EARs of the primary face, for "eyes open"
        self.stop_evt = threading.Event()
        self.pause_until = 0.0
        self.locked_at, self.saw_locked = 0.0, False
        self.commands = queue.Queue()
        self.debug_frame = None               # latest annotated frame for --debug
        self.preview = None                   # (clean frame, closest face landmarks) for the app
        self.pose = None                      # (pitch, yaw) of the closest face
        self.owner_poses = deque(maxlen=200)  # head poses on confirmed-owner frames
        self.seat = None                      # (x0, y0, x1, y1) px: owner's head + shoulders area
        self.seat_ref = None                  # colour histogram of the seat with the owner in it
        self.seat_sim = None                  # similarity of the seat to seat_ref (face lost only)
        self.seat_recent = deque(maxlen=5)    # last few seat similarities, so one odd frame can't flip it
        self.owner_skin = deque(maxlen=120)   # skin share of the eye region on confirmed-owner frames
        self.owner_eye = None                 # average eye-region pattern on confirmed-owner frames
        self.eyes = None                      # (skin share, pattern match, visible) for the closest face
        self.trace = None                     # per-frame CSV for tuning (dry run, or trace=true)
        if cfg.dry_run or cfg.trace:
            path = os.path.join(os.path.dirname(auth.store.path), "sentra_trace.csv")
            if os.path.exists(path):
                with open(path) as f:
                    if f.readline().strip() != TRACE_HEADER:           # columns changed: keep the old file aside
                        f.close()
                        os.replace(path, path[:-4] + f"_{int(time.time())}.csv")
            new = not os.path.exists(path)
            self.trace = open(path, "a", buffering=1)
            if new:
                self.trace.write(TRACE_HEADER + "\n")
        self.thread = threading.Thread(target=self._run, name="sentra-engine", daemon=True)

    # ---------- control (called from the UI thread; applied by the engine thread) ----------
    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_evt.set()
        self.thread.join(timeout=5)

    def pause(self, seconds):
        self.commands.put(("pause", seconds))

    def resume(self):
        self.commands.put(("resume", None))

    def lock_now(self):
        self.commands.put(("lock", "manual"))

    def _apply_commands(self, now):
        while not self.commands.empty():
            cmd, arg = self.commands.get_nowait()
            if cmd == "pause":
                self.pause_until = now + arg
                self.monitor.pause()
                self.on_event("shield_off", "")
            elif cmd == "resume":
                self._resume(now)
            elif cmd == "lock":
                self._lock(arg)
            self._emit_state()

    def _resume(self, now):
        self.pause_until = 0.0
        self.saw_locked = False
        self.scorer.reset()
        self.monitor.resume(now)

    # ---------- loop ----------
    def _open_camera(self):
        cap = cv2.VideoCapture(self.cfg.camera, cv2.CAP_DSHOW if winapi.IS_WINDOWS else cv2.CAP_ANY)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def _run(self):
        cap, period = None, 1.0 / max(self.cfg.fps, 0.5)
        try:
            while not self.stop_evt.is_set():
                tick = time.time()
                self._apply_commands(tick)

                if self.monitor.state == State.PAUSED:
                    if self.pause_until and tick >= self.pause_until:
                        self._resume(tick)
                        self._emit_state()
                    else:
                        cap = self._release(cap)
                        self.stop_evt.wait(0.5)
                        continue

                if winapi.is_locked():
                    # locked by Sentra or by the user (Win+L): camera off until unlock
                    self.saw_locked = True
                    if self.monitor.state != State.LOCKED:
                        self.monitor.mark_locked()
                        self.on_event("shield_off", "")
                        self._emit_state()
                    cap = self._release(cap)
                    self.stop_evt.wait(1.0)
                    continue
                if self.monitor.state == State.LOCKED:
                    # unlocked again (or, in dry run / if locking failed, 5 s later): new grace period
                    if self.saw_locked or tick - self.locked_at >= 5:
                        self._resume(tick)
                        self._emit_state()
                    else:
                        self.stop_evt.wait(0.5)
                        continue

                if cap is None:
                    cap = self._open_camera()
                ok, frame = cap.read()
                if not ok:
                    self.on_event("error", "Camera not available")
                    cap = self._release(cap)
                    self.stop_evt.wait(2.0)
                    continue

                ob = self._observe(frame, tick)
                acts = self.monitor.step(ob)
                if self.trace:
                    self.trace.write(f"{time.strftime('%H:%M:%S', time.localtime(tick))}.{int(tick * 10) % 10},"
                                     f"{self.monitor.state.value},{int(ob.primary)},"
                                     f"{'' if ob.score is None else round(ob.score, 4)},{ob.onlookers},"
                                     f"{'' if self.pose is None else round(self.pose[0], 1)},"
                                     f"{'' if self.pose is None else round(self.pose[1], 1)},"
                                     f"{'' if self.seat_sim is None else round(self.seat_sim, 3)},"
                                     f"{'' if self.eyes is None else round(self.eyes[0], 3)},"
                                     f"{'' if self.eyes is None or self.eyes[1] is None else round(self.eyes[1], 3)},"
                                     f"{'' if self.eyes is None else int(self.eyes[2])},"
                                     f"{' '.join(a.kind + ':' + a.reason for a in acts)}\n")
                for act in acts:
                    if act.kind == "lock":
                        self._lock(act.reason)
                    else:
                        self.on_event(act.kind, act.reason)
                self._emit_state()
                self.stop_evt.wait(max(0.0, period - (time.time() - tick)))
        finally:
            self._release(cap)
            self.lm.close()
            if self.trace:
                self.trace.close()

    def _observe(self, frame, t):
        ts = max(int((t - self.t0) * 1000), self.last_ts + 1)
        self.last_ts = ts
        faces = self.lm.detect_all(frame, ts)
        poses = self.lm.last_poses if len(self.lm.last_poses) == len(faces) else [None] * len(faces)
        order = sorted(range(len(faces)), key=lambda i: _iod(faces[i]), reverse=True)
        faces, poses = [faces[i] for i in order], [poses[i] for i in order]   # closest face first
        self.pose = poses[0] if faces else None

        if not faces:
            self.scorer.reset()
            self.eyes = None
            self.seat_sim = self._seat_similarity(frame)
            self.seat_recent.append(self.seat_sim)
            occupied = float(np.median(self.seat_recent)) >= self.cfg.seat_similarity
            self._debug(frame, [], None)
            return Observation(t, primary=False, occupied=occupied)
        self.seat_sim = None
        self.seat_recent.clear()

        primary, others = faces[0], faces[1:]
        onlookers = sum(_iod(f) >= self.cfg.onlooker_min_iod_px for f in others)

        # Only score frames where the person faces the screen the way the owner normally does.
        # Head down at a phone gives landmarks but a distorted eye region and low scores that
        # would look like a stranger; such frames count as "present, not scored".
        frontal = self._frontal(self.pose)
        ear = float(eye_aspect_ratio(primary))
        if frontal:
            self.open_ear = (self.open_ear + [ear])[-40:]
        base = float(np.percentile(self.open_ear, 80)) if len(self.open_ear) >= 5 else None
        eyes_open = base is None or ear > 0.8 * base
        # Something held in front of the eyes (a phone, a hand) still gives landmarks, and its
        # crop scores like a stranger. Such frames count as "present, not scored", and the
        # window is cleared so they can't leak into the next score.
        crop = periocular_crop(frame, primary)
        visible = self._eyes_visible(crop)
        if not visible:
            self.scorer.reset()
        elif frontal and eyes_open and _iod(primary) >= self.cfg.min_iod_px:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            self.scorer.add(self.auth.emb([periocular_crop(gray, primary)])[0])
        score = self.scorer.score()
        if frontal and visible and score is not None and score >= self.cfg.owner_threshold:
            self._learn_owner(frame, primary)
            self._learn_eyes(crop)
        self._debug(frame, faces, score)
        return Observation(t, primary=True, score=score, onlookers=int(onlookers))

    def _frontal(self, pose):
        """Within max_pitch_dev / max_yaw_dev of the owner's usual head pose (learned from
        confirmed frames). Before anything is learned every pose is accepted."""
        if pose is None or len(self.owner_poses) < 10:
            return True
        bp, by = np.median(np.array(self.owner_poses), axis=0)
        return abs(pose[0] - bp) <= self.cfg.max_pitch_dev and abs(pose[1] - by) <= self.cfg.max_yaw_dev

    @staticmethod
    def _skin_share(crop):
        """Share of skin-coloured pixels in the eye region (YCrCb skin range)."""
        ycc = cv2.cvtColor(crop, cv2.COLOR_BGR2YCrCb)
        cr, cb = ycc[..., 1], ycc[..., 2]
        return float(((cr >= 133) & (cr <= 178) & (cb >= 72) & (cb <= 130)).mean())

    @staticmethod
    def _eye_pattern(crop):
        """Small, contrast-normalised grey version of the eye region. Crops are aligned on the
        eye centres, so any real pair of eyes lines up with it; a phone or a hand doesn't."""
        g = cv2.resize(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), (48, 20), interpolation=cv2.INTER_AREA).astype(np.float32)
        g -= g.mean()
        return g / (np.linalg.norm(g) + 1e-6)

    def _eyes_visible(self, crop):
        """Are there eyes in the eye region, or is something covering them? Compared with the
        owner's own usual values once those are known, so skin tone and lighting don't matter."""
        skin = self._skin_share(crop)
        match = None if self.owner_eye is None else float((self._eye_pattern(crop) * self.owner_eye).sum())
        k = self.cfg.eyes_visible
        need = 0.1                                            # nothing learned yet: only rule out the obvious
        if len(self.owner_skin) >= 10:                        # half the owner's usual, but never more than 0.25,
            need = max(need, min(k * float(np.median(self.owner_skin)), 0.25))   # so light changes can't lock you out
        ok = skin >= need
        if ok and match is not None:
            ok = match >= k * 0.6                             # owner frames match ~0.8-0.95, strangers' eyes ~0.5+
        self.eyes = (skin, match, ok)
        return ok

    def _learn_eyes(self, crop):
        self.owner_skin.append(self._skin_share(crop))
        pat = self._eye_pattern(crop)
        self.owner_eye = pat if self.owner_eye is None else 0.95 * self.owner_eye + 0.05 * pat
        self.owner_eye /= np.linalg.norm(self.owner_eye) + 1e-6

    def _learn_owner(self, frame, face):
        """On confirmed-owner frames: remember the usual head pose and what the seat looks
        like with the owner in it (head, shoulders, clothes)."""
        if self.pose is not None:
            self.owner_poses.append(self.pose)
        h, w = frame.shape[:2]
        x0, y0 = face.min(0)
        x1, y1 = face.max(0)
        fw, fh = x1 - x0, y1 - y0
        # From eye level down over the shoulders and chest: when the head drops to a phone it
        # stays inside this area, and the clothes below barely change.
        eye_y = float(np.mean(eye_centers(face), axis=0)[1])
        self.seat = (int(max(0, x0 - 0.6 * fw)), int(max(0, eye_y)), int(min(w, x1 + 0.6 * fw)), int(min(h, y1 + 1.6 * fh)))
        hist = self._seat_hist(frame)
        if hist is not None:
            self.seat_ref = hist if self.seat_ref is None else 0.9 * self.seat_ref + 0.1 * hist

    def _seat_hist(self, frame):
        x0, y0, x1, y1 = self.seat
        roi = frame[y0:y1, x0:x1]
        if roi.size == 0:
            return None
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [18, 16], [0, 180, 0, 256])   # coarse: steady under small light changes
        return cv2.normalize(hist, hist).astype(np.float32)

    def _seat_similarity(self, frame):
        """How much the seat area still looks like it did with the owner in it (1 = same,
        ~0 = different). High while the owner sits there with the face hidden; low when the
        chair is empty and the background shows."""
        if self.seat is None or self.seat_ref is None:
            return 0.0
        hist = self._seat_hist(frame)
        if hist is None:
            return 0.0
        return float(cv2.compareHist(self.seat_ref, hist, cv2.HISTCMP_CORREL))

    # ---------- helpers ----------
    def _lock(self, reason):
        self.locked_at, self.saw_locked = time.time(), False
        self.monitor.mark_locked()
        self.scorer.reset()
        self.on_event("shield_off", "")
        self.auth.store.log(event="sentra_lock", user=self.user, reason=reason, dry_run=self.cfg.dry_run,
                            score=None if self.monitor.last_score is None else round(self.monitor.last_score, 4))
        if self.cfg.dry_run:
            self.on_event("notice", f"[dry run] would lock: {reason}")
        else:
            winapi.lock_workstation()
        self.on_event("locked", reason)
        self._emit_state()

    def _emit_state(self):
        m = self.monitor
        self.on_event("state", {"state": m.state.value, "score": m.last_score, "shield": m.shield})

    def _release(self, cap):
        if cap is not None:
            cap.release()
        return None

    def _debug(self, frame, faces, score):
        self.preview = (frame, faces[0] if faces else None)
        img = frame.copy()
        for i, f in enumerate(faces):
            x0, y0 = f.min(0).astype(int)
            x1, y1 = f.max(0).astype(int)
            cv2.rectangle(img, (x0, y0), (x1, y1), (0, 200, 0) if i == 0 else (0, 140, 255), 2)
        txt = f"{self.monitor.state.value}  score={'-' if score is None else f'{score:.3f}'}  faces={len(faces)}  seat={'-' if self.seat_sim is None else f'{self.seat_sim:.2f}'}"
        if self.pose is not None:
            txt += f"  pitch={self.pose[0]:.0f} yaw={self.pose[1]:.0f}"
        cv2.putText(img, txt, (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
        self.debug_frame = img
