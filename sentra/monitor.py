"""Presence state machine: turns per-frame observations into lock / privacy-shield decisions.

Pure logic with explicit timestamps (no camera, no OS calls), so it can be unit-tested.

Inputs per tick (an Observation):
  * primary  - is there a usable face in front of the screen (the closest one)?
  * score    - smoothed owner-similarity of that face, or None if it could not be scored yet
               (eyes closed, too far, window not full)
  * onlookers - number of OTHER faces close enough to read the screen

Decisions:
  * no face and an empty seat for away_s      -> lock ("away")
  * score < stranger_threshold for stranger_s   -> lock ("stranger")
  * owner not confirmed for unverified_s        -> lock ("unverified")
  * owner present + onlooker for onlooker_s     -> shield on; onlooker gone -> shield off
"""
from dataclasses import dataclass
from enum import Enum
from typing import List, Optional


class State(str, Enum):
    OWNER = "owner"          # owner confirmed recently
    CHECKING = "checking"    # a face is there, identity not settled
    AWAY = "away"            # nobody in front of the screen
    STRANGER = "stranger"    # someone who is not the owner
    LOCKED = "locked"
    PAUSED = "paused"


@dataclass
class Observation:
    t: float
    primary: bool
    score: Optional[float] = None
    onlookers: int = 0
    occupied: bool = False   # face lost but the seat still looks occupied (e.g. head down at a phone)


@dataclass
class Action:
    kind: str                # "lock" | "shield_on" | "shield_off"
    reason: str = ""


class PresenceMonitor:
    def __init__(self, cfg, now: float):
        self.cfg = cfg
        self.state = State.CHECKING
        self.shield = False
        self.resume(now)

    # ---------- external control ----------
    def resume(self, now: float):
        """Start (or restart after unlock / pause). The person who just armed or unlocked gets
        a grace period of unverified_s to be confirmed as the owner."""
        self.state = State.CHECKING
        self.last_owner = now
        self.absent_since = None
        self.stranger_since = None
        self.onlooker_since = None
        self.onlooker_gone_since = None
        self.last_score = None

    def pause(self):
        self.state = State.PAUSED

    def mark_locked(self):
        self.state = State.LOCKED

    @property
    def active(self):
        return self.state not in (State.LOCKED, State.PAUSED)

    # ---------- per tick ----------
    def step(self, ob: Observation) -> List[Action]:
        if not self.active:
            return []
        c, t, acts = self.cfg, ob.t, []
        self.last_score = ob.score

        if not ob.primary:
            # Face lost. If the seat still looks occupied (head down at a phone, leaning out
            # of frame) that is not "away". An occupied seat can't keep the screen open
            # forever: the owner must be re-confirmed within unverified_s.
            self.stranger_since = None
            if ob.occupied:
                self.absent_since = None
                self.state = State.CHECKING
            else:
                if self.absent_since is None:
                    self.absent_since = t
                # a face dropping out for a moment (turning, a hand, the tracker blinking) is not
                # worth announcing; the away timer still counts from the first missed frame
                self.state = State.AWAY if t - self.absent_since >= c.away_grace_s else State.CHECKING
            acts += self._shield(False, t)
            if self.absent_since is not None and t - self.absent_since >= c.away_s:
                return acts + self._lock("away")
            if t - self.last_owner >= c.unverified_s:
                return acts + self._lock("unverified")
            return acts
        self.absent_since = None

        if ob.score is not None and ob.score >= c.owner_threshold:
            self.last_owner = t
            self.stranger_since = None
            self.state = State.OWNER
        elif ob.score is not None and ob.score < c.stranger_threshold:
            if self.stranger_since is None:
                self.stranger_since = t
            self.state = State.STRANGER
        else:
            # in-between score or unscoreable frame (blink, looking down): a running stranger
            # timer keeps running; a recently confirmed owner stays the owner for a short hold.
            hold = 2 * c.window / max(c.fps, 1e-6)
            if self.stranger_since is not None:
                self.state = State.STRANGER
            elif not (self.state == State.OWNER and t - self.last_owner <= hold):
                self.state = State.CHECKING

        if self.stranger_since is not None and t - self.stranger_since >= c.stranger_s:
            return acts + self._lock("stranger")
        if t - self.last_owner >= c.unverified_s:
            return acts + self._lock("unverified")

        # privacy shield only matters while the owner is the one at the screen
        if ob.onlookers > 0 and self.state == State.OWNER:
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

    def _shield(self, on, t):
        if on == self.shield:
            return []
        self.shield = on
        if not on:
            self.onlooker_gone_since = None
        return [Action("shield_on" if on else "shield_off", "onlooker" if on else "")]

    def _lock(self, reason):
        acts = self._shield(False, 0)
        self.state = State.LOCKED
        return acts + [Action("lock", reason)]
