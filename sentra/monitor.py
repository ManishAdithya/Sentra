"""Presence state machine: turns per-frame observations into lock / privacy-shield decisions.

Pure logic with explicit timestamps (no camera, no OS calls), so it can be unit-tested. All
times are monotonic seconds (time.monotonic in the app), never the wall clock.

Inputs per tick (an Observation):
  * camera   - "ok", or why no usable frame arrived ("no_frames", "open_failed", "frozen")
  * primary  - is the tracked person present in front of the screen?
  * score    - owner similarity of that person from FRESH evidence only, or None if it could
               not be scored (eyes closed, poor image, too far, turned away, not enough frames)
  * onlookers - other tracked faces paying attention to the screen
  * identity_changed - the tracked primary person changed since the last tick
  * blink    - a natural blink of the primary person was seen on this tick
  * familiar - does the eye region look like the owner confirmed earlier this session?
               False only after several new frames in a row say no (a suspected swap);
               None when there is nothing to compare yet

States and what they mean for protection:
  OWNER      owner confirmed from fresh evidence within a short hold
  CHECKING   someone (or an occupied seat) is there; identity not settled
  AWAY       nobody there; away timer running
  STRANGER   fresh evidence says this is not the owner; stranger timer running
  CHALLENGE  liveness: the owner must blink as asked before the deadline
  CAMERA     no trustworthy camera picture; protection degraded, fail-safe timer running
  LOCKING    lock requested, waiting for Windows to confirm
  LOCK_FAILED Windows did not lock; the app covers the screen and keeps retrying
  LOCKED     Windows confirmed locked
  PAUSED     the user paused guarding

Security invariants (tested in tests/test_monitor.py):
  * only fresh scores >= owner_threshold refresh last_owner; nothing else does
  * every non-owner state ends within a bounded time: away_s, stranger_s, camera_fault_lock_s,
    challenge_s, or at the latest unverified_s after the last confirmation
  * an occupied seat is never treated as the owner
  * a change of tracked person drops OWNER immediately
  * after a suspected swap (familiar False), a template score that only just clears
    owner_threshold no longer confirms the owner: it needs recheck_margin more, or the
    familiar eye region back
"""
from dataclasses import dataclass
from enum import Enum
from typing import List, Optional


class State(str, Enum):
    OWNER = "owner"
    CHECKING = "checking"
    AWAY = "away"
    STRANGER = "stranger"
    CHALLENGE = "challenge"
    CAMERA = "camera"
    LOCKING = "locking"
    LOCK_FAILED = "lock_failed"
    LOCKED = "locked"
    PAUSED = "paused"


INERT = (State.LOCKED, State.PAUSED, State.LOCKING, State.LOCK_FAILED)


@dataclass
class Observation:
    t: float
    primary: bool
    score: Optional[float] = None
    onlookers: int = 0
    occupied: bool = False   # face lost but the seat still looks occupied (e.g. head down at a phone)
    camera: str = "ok"
    identity_changed: bool = False
    blink: bool = False
    eyes_closed_s: float = 0.0
    quality: str = ""        # why the frame wasn't scored for image reasons ("dark", "blur", ...)
    familiar: Optional[bool] = None


@dataclass
class Action:
    kind: str                # "lock" | "shield_on" | "shield_off" | "challenge" | "gaze_challenge" | "swap"
    reason: str = ""


class PresenceMonitor:
    def __init__(self, cfg, now: float):
        self.cfg = cfg
        self.state = State.CHECKING
        self.shield = False
        self.lock_reason = ""
        self.resume(now)

    # ---------- external control ----------
    def resume(self, now: float, grace: float = None):
        """Start (or restart after unlock / pause / wake). The person who just armed or unlocked
        gets `grace` seconds (default unverified_s) to be confirmed as the owner."""
        c = self.cfg
        grace = c.unverified_s if grace is None else min(grace, c.unverified_s)
        self.state = State.CHECKING
        self.last_owner = now - (c.unverified_s - grace)
        self.absent_since = None
        self.stranger_since = None
        self.onlooker_since = None
        self.onlooker_gone_since = None
        self.camera_since = None
        self.challenge_until = None
        self.last_live = now
        self.last_score = None
        self.lock_reason = ""
        self.resumed_at = now
        self.suspect = False                     # a swap is suspected; cleared by a strong confirmation
        self.lost_since = None                   # the face was lost at this time (any reason)

    def pause(self):
        self.state = State.PAUSED
        self.challenge_until = None

    def mark_locked(self):
        """Windows reported locked (Sentra's lock confirmed, or the user pressed Win+L)."""
        self.state = State.LOCKED
        self.challenge_until = None

    def mark_lock_failed(self):
        self.state = State.LOCK_FAILED

    @property
    def active(self):
        return self.state not in INERT

    # ---------- liveness ----------
    def challenge_passed(self, t):
        if self.challenge_until is not None:
            self.challenge_until = None
            self.last_live = t
            if self.state == State.CHALLENGE:
                self.state = State.CHECKING

    def challenge_failed(self, t):
        """The engine judged the challenge failed early (e.g. the eyes didn't follow the dot):
        lock on the next step instead of waiting for the time limit."""
        if self.challenge_until is not None:
            self.challenge_until = t

    @property
    def in_challenge(self):
        return self.challenge_until is not None

    # ---------- per tick ----------
    def step(self, ob: Observation) -> List[Action]:
        if not self.active:
            return []
        c, t, acts = self.cfg, ob.t, []

        if ob.camera != "ok":
            return self._camera_fault(ob)
        self.camera_since = None
        self.last_score = ob.score
        if ob.blink and ob.primary:
            self.last_live = t

        if self.challenge_until is not None and t >= self.challenge_until:
            return acts + self._lock("liveness")

        if not ob.primary:
            # Face lost. If the seat still looks occupied (head down at a phone, leaning out
            # of frame) that is not "away". An occupied seat can't keep the screen open
            # forever: the owner must be re-confirmed within unverified_s.
            self.stranger_since = None
            if self.lost_since is None:
                self.lost_since = t
            if ob.occupied:
                self.absent_since = None
                self.state = State.CHECKING
            else:
                if self.absent_since is None:
                    self.absent_since = t
                # a face dropping out for a moment (turning, a hand, the tracker blinking) is not
                # worth announcing; the away timer still counts from the first missed frame
                self.state = State.AWAY if t - self.absent_since >= c.away_grace_s else State.CHECKING
            if self.challenge_until is not None and self.state != State.AWAY:
                self.state = State.CHALLENGE
            acts += self._shield(False, t)
            if self.absent_since is not None and t - self.absent_since >= c.away_s:
                return acts + self._lock("away")
            if t - self.last_owner >= c.unverified_s:
                return acts + self._lock(self._unverified_reason(ob))
            return acts
        # a face after the seat was empty for a while: maybe the owner coming back, maybe a phone
        # replaying a video of them, held up after they left
        returned = self.absent_since is not None and t - self.absent_since >= c.return_check_s
        self.absent_since = None
        # The face back after being hidden for a moment (rubbing the eyes, a sneeze) keeps its
        # track, so no dot. But it may be someone else, and one who keeps their head turned is
        # never scored: it must be confirmed again as soon as a new face would be.
        if self.lost_since is not None and t - self.lost_since >= c.away_grace_s / 2:
            if self.state == State.OWNER:
                self.state = State.CHECKING
            self.last_owner = min(self.last_owner, t - c.unverified_s + min(c.new_face_verify_s, c.unverified_s))
        self.lost_since = None

        if ob.identity_changed:
            # a different tracked person: nothing confirmed about the previous one carries over
            self.stranger_since = None
            if self.state == State.OWNER:
                self.state = State.CHECKING
            # a new face must show a natural blink reasonably soon, not after a full window
            self.last_live = min(self.last_live, t - c.liveness_window_s + min(30.0, c.liveness_window_s))
            # and be confirmed soon: frames turned away from the screen are not scored (so the
            # owner glancing aside never looks like a stranger), which must not let someone who
            # just sat down keep their head turned for the full unverified_s
            self.last_owner = min(self.last_owner, t - c.unverified_s + min(c.new_face_verify_s, c.unverified_s))

        # A video of the owner matches and blinks, but can't follow a dot it has never seen. So a face
        # that comes back after the seat was empty, or a different tracked face, must follow the dot.
        # (Not for the first face just after arming or unlocking: that person has just proved it.)
        if c.gaze_check and self.challenge_until is None and                 (returned or (ob.identity_changed and t - self.resumed_at >= c.new_face_verify_s / 2)):
            self.challenge_until = t + c.gaze_challenge_s
            acts.append(Action("gaze_challenge", "returned" if returned else "new face"))

        # The same tracked face, but the eyes no longer look like the owner confirmed earlier this
        # session: someone may have slid into the seat without the face leaving the frame. A
        # relative can clear owner_threshold on the template alone, so that no longer suffices.
        if ob.familiar is False and not self.suspect:
            self.suspect = True
            self.stranger_since = None
            if self.state == State.OWNER:
                self.state = State.CHECKING
            self.last_owner = min(self.last_owner, t - c.unverified_s + min(c.new_face_verify_s, c.unverified_s))
            acts.append(Action("swap", "eye region changed"))

        challenged = self.challenge_until is not None
        confirms = ob.score is not None and ob.score >= c.owner_threshold and (
            not self.suspect or ob.familiar is True or ob.score >= c.owner_threshold + c.recheck_margin)
        if confirms and not challenged:
            self.last_owner = t
            self.stranger_since = None
            self.state = State.OWNER
            self.suspect = False
        elif ob.score is not None and ob.score < c.stranger_threshold:
            if self.stranger_since is None:
                self.stranger_since = t
            self.state = State.STRANGER
        else:
            # in-between score or unscoreable frame (blink, looking down, poor light): a running
            # stranger timer keeps running; a recently confirmed owner stays the owner for a short hold.
            hold = 2 * c.window / max(c.fps, 1e-6)
            if self.stranger_since is not None:
                self.state = State.STRANGER
            elif not (self.state == State.OWNER and t - self.last_owner <= hold):
                self.state = State.CHECKING
        if challenged and self.state != State.STRANGER:
            self.state = State.CHALLENGE

        if self.stranger_since is not None and t - self.stranger_since >= c.stranger_s:
            return acts + self._lock("stranger")
        if t - self.last_owner >= c.unverified_s:
            return acts + self._lock(self._unverified_reason(ob))

        # passive liveness: a confirmed owner who hasn't blinked for a long time is asked to
        if c.liveness_checks and self.state == State.OWNER and not challenged \
                and t - self.last_live >= c.liveness_window_s:
            self.challenge_until = t + c.challenge_s
            self.state = State.CHALLENGE
            acts.append(Action("challenge", "no blink seen"))

        # privacy shield only matters while the owner is the one at the screen
        if ob.onlookers > 0 and self.state in (State.OWNER, State.CHALLENGE):
            self.onlooker_gone_since = None
            if self.onlooker_since is None:
                self.onlooker_since = t
            if t - self.onlooker_since >= c.onlooker_s:
                acts += self._shield(True, t)
        else:
            self.onlooker_since = None
            if self.shield:
                if self.onlooker_gone_since is None:
                    self.onlooker_gone_since = t
                if t - self.onlooker_gone_since >= c.onlooker_clear_s:
                    acts += self._shield(False, t)
        return acts

    def _camera_fault(self, ob):
        """No trustworthy picture. Nothing can be confirmed; the fail-safe timer and the
        unverified timer both keep running. The shield stays as it was (fail safe)."""
        c, t = self.cfg, ob.t
        self.last_score = None
        if self.camera_since is None:
            self.camera_since = t
        self.state = State.CAMERA
        if t - self.camera_since >= c.camera_fault_lock_s:
            return self._lock("camera")
        if t - self.last_owner >= c.unverified_s:
            return self._lock("unverified")
        return []

    def _unverified_reason(self, ob):
        return "asleep" if ob.eyes_closed_s >= 10.0 else "unverified"

    def _shield(self, on, t):
        if on == self.shield:
            return []
        self.shield = on
        if not on:
            self.onlooker_gone_since = None
        return [Action("shield_on" if on else "shield_off", "onlooker" if on else "")]

    def _lock(self, reason):
        acts = self._shield(False, 0)
        self.state = State.LOCKING
        self.lock_reason = reason
        self.challenge_until = None
        return acts + [Action("lock", reason)]
