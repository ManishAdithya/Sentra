"""Guard loop: camera frames -> tracked faces -> owner score -> PresenceMonitor -> actions.

Runs in a background thread. Design rules that keep it fail-safe:
  * The camera is read by its own thread (camera.CameraSource). This loop only takes the newest
    frame, never processes the same frame twice, and treats an old or frozen frame as a camera
    problem, so a hung driver can't freeze the security timers.
  * Every timer uses the monotonic clock. Wall-clock time is used only for log lines.
  * Each loop iteration updates a heartbeat. The UI's watchdog treats a stale heartbeat or a dead
    thread as an engine failure and never shows "guarding" for an engine that isn't running.
  * A lock is a request until Windows reports the session locked (winapi.LockRequest). A lock that
    can't be confirmed is reported as failed, and the app covers the screen and keeps retrying.
  * A large gap between iterations means the PC slept. All evidence from before is discarded and
    the owner must be confirmed again within resume_verify_s.
While Windows is locked the camera is released; when the user unlocks (with Windows' own PIN or
Hello), monitoring resumes with a fresh grace period.
"""
import os
import queue
import random
import threading
import time
import traceback
from collections import deque

import cv2
import numpy as np

from periocular.detect import eye_aspect_ratio, eye_centers, gaze, periocular_crop
from periocular.liveness import GazeChallenge

from . import camera as camlib
from . import quality, winapi
from .monitor import Observation, PresenceMonitor, State
from .tracking import FaceTracker

TRACE_HEADER = ("time,state,primary,track,score,fresh,onlookers,pitch,yaw,gaze_x,gaze_y,seat_sim,skin,eye_match,eyes_visible,"
                "quality,camera,latency_ms,ref_sim,actions")
WAKE_GAP_S = 20.0          # an iteration gap this long means the PC was asleep
LOCKED_RETRY_S = 10.0      # after a failed lock, try again this often


def _iod(pts):
    r, l = eye_centers(pts)
    return float(np.linalg.norm(l - r))


class Engine:
    def __init__(self, cfg, auth, scorer, user, on_event, clock=time.monotonic, camera=None, landmarker=None,
                 rng=None):
        self.cfg, self.auth, self.scorer, self.user = cfg, auth, scorer, user
        self.on_event = on_event              # callback(kind, payload) -> UI thread queue
        self.clock = clock
        self.rng = rng or random.SystemRandom()
        self.monitor = PresenceMonitor(cfg, clock())
        if landmarker is None:
            from periocular.detect import Landmarker
            landmarker = Landmarker(video=True, num_faces=cfg.max_faces, head_pose=True)
        self.lm = landmarker
        self.cam = camera or camlib.CameraSource(cfg.camera, clock=clock)
        self.frozen = camlib.FrozenDetector(cfg.frozen_s)
        # a face hidden for less than return_check_s (rubbing the eyes, a sneeze) keeps its track:
        # longer and it counts as someone returning (dot challenge)
        self.tracker = FaceTracker(coast_s=min(cfg.return_check_s, 10.0))
        self.t0, self.last_ts = clock(), -1
        self.stop_evt = threading.Event()
        self.pause_until = 0.0
        self.locked_at, self.saw_locked = 0.0, False
        self.lock_req = None                  # winapi.LockRequest while a lock is being confirmed
        self.lock_failed_at = None
        self.commands = queue.Queue()
        self.heartbeat = clock()              # monotonic time of the last loop iteration
        self.error = None                     # traceback text if the loop died
        self.last_seq = -1
        self.last_frame_t = None
        self.cam_restarts = []                # monotonic times of camera restarts (bounded)
        self.latency = 0.0                    # smoothed seconds per analysed frame
        self.health = {"camera": camlib.STARTING, "remote": winapi.is_remote_session(), "quality": "",
                       "detail": ""}
        self.preview = None                   # (clean frame, primary face landmarks) for the app
        self.pose = None                      # (pitch, yaw) of the primary face
        self.track_id = None
        # eyes of the primary person: open-eye EAR history, closure tracking, blinks
        self.open_ear = []
        self.closed_since = None
        self.blinks = 0                       # blinks counted since the current challenge began
        self.challenge_need = 0
        self.gaze_ch = None                   # running dot challenge (a face came back / a new face)
        self.owner_poses = deque(maxlen=200)  # head poses on confirmed-owner frames
        self.owner_gazes = deque(maxlen=200)  # where the owner's eyes point on confirmed frames
        self.gaze = None                      # (horizontal, vertical) gaze of the primary face
        self.seat = None                      # (x0, y0, x1, y1) px: owner's head + shoulders area
        self.seat_ref = None                  # colour histogram of the seat with the owner in it
        self.seat_sim = None                  # similarity of the seat to seat_ref (face lost only)
        self.seat_recent = deque(maxlen=5)    # last few seat similarities, so one odd frame can't flip it
        self.owner_skin = deque(maxlen=120)   # skin share of the eye region on confirmed-owner frames
        self.owner_eye = None                 # average eye-region pattern on confirmed-owner frames
        self.eyes = None                      # (skin share, pattern match, visible) for the primary face
        # swap check: how the confirmed owner's eye region looked earlier this session
        self.owner_ref = None                 # unit raw-embedding reference (slow average)
        self.win_mean = None                  # mean of the current scoring window
        self.ref_sim = None                   # cosine of win_mean to owner_ref
        self.unfamiliar = 0                   # new frames in a row below swap_similarity
        self.last_emb_t = None                # time of the newest embedding already counted
        self.trace = None                     # per-frame CSV for tuning (dry run, or trace=true)
        if (cfg.dry_run or cfg.trace) and auth is not None:
            self._open_trace(os.path.join(os.path.dirname(auth.store.path), "sentra_trace.csv"))
        self.thread = threading.Thread(target=self._run, name="sentra-engine", daemon=True)

    def _open_trace(self, path):
        if os.path.exists(path):
            with open(path) as f:
                same = f.readline().strip() == TRACE_HEADER
            if not same:                                              # columns changed: keep the old file aside
                os.replace(path, path[:-4] + f"_{int(time.time())}.csv")
        new = not os.path.exists(path)
        self.trace = open(path, "a", buffering=1)
        if new:
            self.trace.write(TRACE_HEADER + "\n")

    # ---------- control (called from the UI thread; applied by the engine thread) ----------
    def start(self):
        self.heartbeat = self.clock()
        self.thread.start()

    def stop(self, wait=5.0):
        self.stop_evt.set()
        if self.thread.is_alive() and self.thread is not threading.current_thread():
            self.thread.join(timeout=wait)
        self.cam.stop()

    def pause(self, seconds):
        self.commands.put(("pause", seconds))

    def resume(self):
        self.commands.put(("resume", None))

    def lock_now(self):
        self.commands.put(("lock", "manual"))

    @property
    def alive(self):
        return self.thread.is_alive() and self.error is None

    def heartbeat_age(self, now=None):
        return (now if now is not None else self.clock()) - self.heartbeat

    def _apply_commands(self, now):
        while True:
            try:
                cmd, arg = self.commands.get_nowait()
            except queue.Empty:
                return
            if cmd == "pause":
                self.pause_until = now + arg
                self.monitor.pause()
                self.lock_req = None
                self.on_event("shield_off", "")
                self._log(event="sentra_paused", minutes=round(arg / 60))
            elif cmd == "resume":
                self._resume(now)
            elif cmd == "lock":
                self._request_lock(arg, now)
            self._emit_state()

    def _resume(self, now, grace=None):
        self.pause_until = 0.0
        self.saw_locked = False
        self.lock_req, self.lock_failed_at = None, None
        self._forget(now)
        self.monitor.resume(now, grace)

    def _forget(self, now):
        """Throw away every observation: nothing seen before this point may count later."""
        self.scorer.reset()
        self.tracker.reset()
        self.frozen.reset()
        self.open_ear, self.closed_since = [], None
        self.seat_recent.clear()
        self.track_id = None
        self.gaze_ch = None
        self.owner_ref, self.win_mean, self.ref_sim = None, None, None
        self.unfamiliar, self.last_emb_t = 0, None

    # ---------- loop ----------
    def _run(self):
        period = 1.0 / max(self.cfg.fps, 0.5)
        errors, last_iter = 0, None
        try:
            while not self.stop_evt.is_set():
                tick = self.clock()
                self.heartbeat = tick
                if last_iter is not None and tick - last_iter >= WAKE_GAP_S:
                    self._on_wake(tick, tick - last_iter)
                last_iter = tick
                try:
                    wait = self._iterate(tick, period)
                    errors = 0
                except Exception:
                    errors += 1
                    self._log(event="engine_error", detail=traceback.format_exc(limit=3)[-400:])
                    if errors >= 3:
                        raise                                  # the watchdog takes it from here
                    wait = 0.5
                self.stop_evt.wait(max(0.0, wait))
        except Exception:
            self.error = traceback.format_exc()
            self.on_event("fault", "The guard stopped unexpectedly.")
        finally:
            self.cam.stop()
            try:
                self.lm.close()
            except Exception:
                pass
            if self.trace:
                self.trace.close()

    def _iterate(self, tick, period):
        """One pass of the loop. Returns how long to wait before the next one."""
        self._apply_commands(tick)
        m = self.monitor

        if m.state == State.PAUSED:
            if self.pause_until and tick >= self.pause_until:
                self._resume(tick)
                self._log(event="sentra_resumed")
                self._emit_state()
            else:
                self.cam.stop()
                return 0.5

        if self.lock_req is not None:
            return self._confirm_lock(tick)

        if winapi.is_locked():
            # locked by Sentra or by the user (Win+L): camera off until unlock
            self.saw_locked = True
            if m.state != State.LOCKED:
                self._log(event="windows_locked")
                m.mark_locked()
                self.on_event("shield_off", "")
                self._emit_state()
            self.cam.stop()
            return 1.0
        if m.state == State.LOCKED:
            # unlocked again (or, in dry run, 5 s later): new grace period
            if self.saw_locked or (self.cfg.dry_run and tick - self.locked_at >= 5):
                self._resume(tick)
                self._emit_state()
            else:
                return 0.5

        if m.state == State.LOCK_FAILED and tick - (self.lock_failed_at or tick) >= LOCKED_RETRY_S:
            self._request_lock(m.lock_reason or "retry", tick)
            return 0.25

        # ---- camera ----
        self.cam.start()
        frame, ft, seq = self.cam.latest()
        status = self.cam.health(tick, self.cfg.camera_timeout_s)
        if status in (camlib.NO_FRAMES, camlib.OPEN_FAILED):
            self._restart_camera(tick)
            return self._step(Observation(tick, False, camera=status), None, tick)
        if status == camlib.STARTING:
            self.health["camera"] = status
            return 0.2
        if seq == self.last_seq:
            return 0.05                                       # no new picture yet: never re-use one
        self.last_seq = seq
        self.cam_restarts = [r for r in self.cam_restarts if tick - r < 120]
        if self.frozen.update(frame, ft):
            return self._step(Observation(tick, False, camera=camlib.FROZEN), frame, tick)

        t_start = self.clock()
        ob = self._observe(frame, ft)
        self.latency = 0.8 * self.latency + 0.2 * (self.clock() - t_start) if self.latency else self.clock() - t_start
        if m.state == State.LOCK_FAILED:
            # the lock didn't take; the screen is covered. The owner's fresh confirmation uncovers it.
            if ob.score is not None and ob.score >= self.cfg.owner_threshold:
                self._resume(tick, self.cfg.unverified_s)
                self.on_event("cover_off", "")
                self._log(event="lock_failed_cleared", reason="owner confirmed")
            self._emit_state()
            return period
        wait = self._step(ob, frame, tick)
        if m.in_challenge:
            return min(wait, 1.0 / 12)                         # sample fast enough to see blinks
        return max(0.0, period - (self.clock() - tick))

    def _step(self, ob, frame, tick):
        self.health["camera"] = ob.camera
        self.health["quality"] = ob.quality
        self.health["detail"] = camlib.MESSAGES.get(ob.camera, "")
        was_suspect = self.monitor.suspect
        acts = self.monitor.step(ob)
        self._update_owner_ref(was_suspect)
        if self.trace:
            self._trace(ob, acts)
        for act in acts:
            if act.kind == "lock":
                self._request_lock(act.reason, tick)
            elif act.kind == "challenge":
                self._start_challenge()
            elif act.kind == "gaze_challenge":
                self._start_gaze_challenge(ob.t, act.reason)
            elif act.kind == "swap":
                self._log(event="swap_suspected", score=None if ob.score is None else round(ob.score, 4),
                          similarity=None if self.ref_sim is None else round(self.ref_sim, 3))
            else:
                self.on_event(act.kind, act.reason)
        self._emit_state()
        return 1.0 / max(self.cfg.fps, 0.5) - (self.clock() - tick)

    def _restart_camera(self, now):
        """Bounded camera recovery: at most 3 restarts per 2 minutes, 3 s apart."""
        recent = [r for r in self.cam_restarts if now - r < 120]
        if len(recent) >= 3 or (recent and now - recent[-1] < 3.0):
            return
        self.cam.stop(wait=1.0)
        self.cam.start()
        self.cam_restarts = recent + [now]
        self._log(event="camera_restart", status=self.health.get("camera"))

    def _on_wake(self, now, gap):
        """The PC slept (or the process was frozen): nothing seen before counts any more."""
        self.cam.stop(wait=1.0)
        self._forget(now)
        self._log(event="wake", slept_s=round(gap))
        if self.monitor.active:
            self.monitor.resume(now, self.cfg.resume_verify_s)
            self._emit_state()

    # ---------- observation ----------
    def _observe(self, frame, t):
        ts = max(int((t - self.t0) * 1000), self.last_ts + 1)
        self.last_ts = ts
        faces = self.lm.detect_all(frame, ts)
        poses = self.lm.last_poses if len(self.lm.last_poses) == len(faces) else [None] * len(faces)
        dt = t - self.last_frame_t if self.last_frame_t is not None else 0.25
        self.last_frame_t = t
        prim = self.tracker.update(faces, poses, t)
        changed = self.tracker.changed
        if changed:
            self.scorer.reset()                               # never mix two people's evidence
            self.open_ear, self.closed_since = [], None
        onlookers = self.tracker.onlookers(t, dt, self.cfg.onlooker_min_iod_px, self.cfg.onlooker_sensitivity)
        self.pose = prim.pose if prim is not None else None
        self.track_id = prim.id if prim is not None else None

        if prim is None:
            self.scorer.reset()
            self.eyes = None
            self.gaze = None
            self._gaze_tick(t)
            self.seat_sim = self._seat_similarity(frame)
            self.seat_recent.append(self.seat_sim)
            occupied = float(np.median(self.seat_recent)) >= self.cfg.seat_similarity
            self._debug(frame, faces, None)
            return Observation(t, primary=False, occupied=occupied, onlookers=0,
                               eyes_closed_s=self._closed_for(t))
        self.seat_sim = None
        self.seat_recent.clear()
        pts = prim.pts

        # Only score frames where the person faces the screen the way the owner normally does:
        # head angle and eye direction both close to the owner's usual. Head down at a phone,
        # a turned head or a sideways glance gives landmarks but a changed eye region, and the
        # real owner then scores like a stranger; such frames count as "present, not scored".
        self.gaze = gaze(pts)
        self._gaze_tick(t)
        frontal = self._frontal(self.pose, self.gaze)
        ear = float(eye_aspect_ratio(pts))
        eyes_open, blink = self._eyes(ear, t, frontal)
        # Something held in front of the eyes (a phone, a hand) still gives landmarks, and its
        # crop scores like a stranger. Such frames count as "present, not scored", and the
        # window is cleared so they can't leak into the next score.
        crop = periocular_crop(frame, pts)
        gray_crop = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        q = quality.assess(gray_crop, _iod(pts), self.cfg.min_iod_px)
        visible = self._eyes_visible(crop)
        if not visible:
            self.scorer.reset()
        elif frontal and eyes_open and q.ok:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            self.scorer.add(self.auth.emb([periocular_crop(gray, pts)])[0], t, prim.id)
        score = self.scorer.score(t)
        familiar = self._familiar(t)
        if frontal and visible and q.ok and score is not None and score >= self.cfg.owner_threshold \
                and not self.monitor.in_challenge:
            self._learn_owner(frame, pts)
            self._learn_eyes(crop)
        self._debug(frame, faces, score)
        return Observation(t, primary=True, score=score, onlookers=int(onlookers), identity_changed=changed,
                           blink=blink, familiar=familiar, eyes_closed_s=self._closed_for(t),
                           quality="" if q.ok or not visible else q.reason)

    def _eyes(self, ear, t, frontal):
        """Eyes open? And did a blink just end? At 4 frames a second a blink is often a single
        frame with the eyes clearly closed between open frames; closures longer than 0.8 s are
        not blinks (looking down, dozing)."""
        if frontal:
            self.open_ear = (self.open_ear + [ear])[-40:]
        base = float(np.percentile(self.open_ear, 80)) if len(self.open_ear) >= 5 else None
        if base is None:
            return True, False
        closed = ear < 0.7 * base
        blink = False
        if closed:
            self.closed_since = t if self.closed_since is None else self.closed_since
        else:
            if self.closed_since is not None and t - self.closed_since <= 0.8:
                blink = True
                if self.monitor.in_challenge and self.gaze_ch is None:      # blinks don't pass a dot challenge
                    self.blinks += 1
                    if self.blinks >= self.challenge_need:
                        self.monitor.challenge_passed(t)
                        self._log(event="liveness_passed", blinks=self.blinks)
                        self.on_event("challenge_done", "")
            self.closed_since = None
        return ear > 0.8 * base, blink

    def _closed_for(self, t):
        return 0.0 if self.closed_since is None else t - self.closed_since

    GAZE_LEAD_S = 1.5

    def _start_gaze_challenge(self, t, reason):
        self.gaze_ch = GazeChallenge(lead=self.GAZE_LEAD_S, rng=self.rng)
        self.gaze_ch.start(t)
        self._log(event="gaze_challenge", reason=reason)
        self.on_event("gaze_challenge", {"targets": [list(p) for p in self.gaze_ch.targets],
                                         "seconds": self.gaze_ch.seconds, "lead": self.GAZE_LEAD_S,
                                         "reason": reason})

    def _gaze_tick(self, t):
        """Feed the running dot challenge the primary face's gaze (None when no face) and act on it."""
        ch = self.gaze_ch
        if ch is None:
            return
        if not self.monitor.in_challenge:                      # locked, paused or timed out meanwhile
            self.gaze_ch = None
            return
        st = ch.update(self.gaze, t)
        if st == "running":
            return
        self.gaze_ch = None
        self._log(event="gaze_" + ("passed" if st == "pass" else "failed"), score=round(ch.score, 3))
        if st == "pass":
            self.monitor.challenge_passed(t)
        else:
            self.monitor.challenge_failed(t)
        self.on_event("challenge_done", "")

    def _start_challenge(self):
        self.blinks = 0
        self.challenge_need = self.rng.randint(2, 3)
        self._log(event="liveness_challenge", required=self.challenge_need)
        self.on_event("challenge", {"blinks": self.challenge_need, "seconds": self.cfg.challenge_s})

    # Until the owner's usual pose and gaze are learned (first seconds of guarding), these
    # absolute limits stand in: wide enough for a webcam above or beside the screen.
    START_POSE_DEV = 25.0
    START_GAZE_DEV = 0.2

    def _frontal(self, pose, eyes_dir=None):
        """Facing the screen the way the owner does: head within max_pitch_dev / max_yaw_dev and
        eyes within max_gaze_dev of the owner's usual (learned from confirmed frames)."""
        c = self.cfg
        if pose is not None:
            if len(self.owner_poses) >= 10:
                bp, by = np.median(np.array(self.owner_poses), axis=0)
                if abs(pose[0] - bp) > c.max_pitch_dev or abs(pose[1] - by) > c.max_yaw_dev:
                    return False
            elif abs(pose[1]) > self.START_POSE_DEV:      # pitch depends on camera height
                return False
        if eyes_dir is not None:
            if len(self.owner_gazes) >= 10:
                gx, gy = np.median(np.array(self.owner_gazes), axis=0)
                dev = max(abs(eyes_dir[0] - gx), abs(eyes_dir[1] - gy))
                if dev > c.max_gaze_dev:
                    return False
            elif max(abs(eyes_dir[0]), abs(eyes_dir[1])) > self.START_GAZE_DEV:
                return False
        return True

    @staticmethod
    def _skin_share(crop):
        """Share of skin-coloured pixels in the eye region (YCrCb skin range). Only used relative
        to the owner's own learned value, never as an absolute skin test."""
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

    # ---------- swap check ----------
    REF_ALPHA = 0.05                          # per new frame: the reference follows slow light changes only

    def _familiar(self, t):
        """Compare the scoring window with the owner seen earlier this session. False only after
        swap_ticks new frames in a row fall below swap_similarity; None when nothing to compare."""
        self.win_mean = m = self.scorer.mean(t)
        if m is None or self.owner_ref is None:
            self.ref_sim = None
            return None
        self.ref_sim = sim = float(m @ self.owner_ref)
        newest = self.scorer.newest()
        if newest != self.last_emb_t:                     # count each new frame once
            self.last_emb_t = newest
            # only a full window counts against the person: the first frames after the eyes were
            # covered or rubbed (red, watery, half-open) don't look like the usual owner yet
            full = self.scorer.fresh_count(t) >= self.cfg.window
            self.unfamiliar = self.unfamiliar + 1 if sim < self.cfg.swap_similarity and full else 0
        if self.unfamiliar >= self.cfg.swap_ticks:
            return False
        return True if sim >= self.cfg.swap_similarity else None

    def _update_owner_ref(self, was_suspect):
        """Learn the reference only from a confirmed owner whose window looks familiar (so a slow
        slide into the seat can't drag it along). After a suspected swap is cleared by a strong
        confirmation (e.g. glasses put on), start the reference again from the current window."""
        m, mon = self.win_mean, self.monitor
        if was_suspect and not mon.suspect:
            self.unfamiliar = 0                           # cleared: never flag the same evidence twice
        if m is None or mon.state != State.OWNER or mon.suspect or self.scorer.fresh_count() < self.cfg.window:
            return
        if self.owner_ref is None or (was_suspect and not mon.suspect):
            self.owner_ref, self.unfamiliar = m.copy(), 0
        elif self.ref_sim is not None and self.ref_sim >= self.cfg.swap_similarity:
            r = (1 - self.REF_ALPHA) * self.owner_ref + self.REF_ALPHA * m
            self.owner_ref = r / (np.linalg.norm(r) + 1e-12)

    def _learn_owner(self, frame, face):
        """On fresh confirmed-owner frames only: remember the usual head pose and what the seat
        looks like with the owner in it (head, shoulders, clothes). Slow averaging, so a single
        odd frame can't move the reference far."""
        if self.pose is not None:
            self.owner_poses.append(self.pose)
        if self.gaze is not None:
            self.owner_gazes.append(self.gaze)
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
        chair is empty and the background shows. Never evidence of identity."""
        if self.seat is None or self.seat_ref is None:
            return 0.0
        hist = self._seat_hist(frame)
        if hist is None:
            return 0.0
        return float(cv2.compareHist(self.seat_ref, hist, cv2.HISTCMP_CORREL))

    # ---------- locking ----------
    def _request_lock(self, reason, now):
        if self.lock_req is not None and self.lock_req.result == "pending":
            return
        self.monitor.state = State.LOCKING
        self.monitor.lock_reason = reason
        self.lock_reason = reason
        self.on_event("shield_off", "")
        self.lock_req = winapi.LockRequest(now, self.cfg.lock_confirm_s, self.cfg.lock_retries,
                                           dry_run=self.cfg.dry_run)
        self.lock_req.attempt(now)
        self._emit_state()
        self._confirm_lock(now)

    def _confirm_lock(self, now):
        req = self.lock_req
        res = req.poll(now)
        if res == "pending":
            return 0.25
        self.lock_req = None
        reason, score = self.lock_reason, self.monitor.last_score
        score = None if score is None else round(score, 4)
        if res == "confirmed":
            self.locked_at, self.saw_locked = now, False
            self.monitor.mark_locked()
            self._forget(now)
            self.cam.stop()
            self._log(event="sentra_lock", reason=reason, dry_run=self.cfg.dry_run, score=score, confirmed=True,
                      attempts=req.attempts)
            if self.cfg.dry_run:
                self.on_event("notice", f"[test mode] would lock: {reason}")
            self.on_event("locked", reason)
        else:
            self.lock_failed_at = now
            self.monitor.mark_lock_failed()
            self._log(event="sentra_lock_failed", reason=reason, score=score, attempts=req.attempts,
                      api_ok=req.api_ok)
            self.on_event("lock_failed", reason)
        self._emit_state()
        return 0.25

    # ---------- helpers ----------
    def _log(self, **event):
        try:
            if self.auth is not None:
                self.auth.store.log(user=self.user, **event)
        except Exception:
            pass                                              # logging must never break guarding

    def _emit_state(self):
        m = self.monitor
        self.on_event("state", {"state": m.state.value, "score": m.last_score, "shield": m.shield,
                                "camera": self.health.get("camera"), "quality": self.health.get("quality"),
                                "detail": self.health.get("detail"), "remote": self.health.get("remote"),
                                "reason": m.lock_reason})

    def _trace(self, ob, acts):
        p = self.pose
        g = self.gaze
        e = self.eyes
        self.trace.write(
            f"{time.strftime('%H:%M:%S')},{self.monitor.state.value},{int(ob.primary)},{self.track_id or ''},"
            f"{'' if ob.score is None else round(ob.score, 4)},{self.scorer.fresh_count(ob.t)},{ob.onlookers},"
            f"{'' if p is None else round(p[0], 1)},{'' if p is None else round(p[1], 1)},"
            f"{'' if g is None else round(g[0], 3)},{'' if g is None else round(g[1], 3)},"
            f"{'' if self.seat_sim is None else round(self.seat_sim, 3)},"
            f"{'' if e is None else round(e[0], 3)},{'' if e is None or e[1] is None else round(e[1], 3)},"
            f"{'' if e is None else int(e[2])},{ob.quality},{ob.camera},{round(self.latency * 1000)},"
            f"{'' if self.ref_sim is None else round(self.ref_sim, 3)},"
            f"{' '.join(a.kind + ':' + a.reason for a in acts)}\n")

    def _debug(self, frame, faces, score):
        """Latest frame and the primary person's landmarks, for the app's eyes-only live view."""
        prim = self.tracker.tracks.get(self.tracker.primary)
        self.preview = (frame, prim.pts if prim is not None and not prim.missing else None)
