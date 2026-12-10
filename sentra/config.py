r"""Sentra settings. Defaults live here; the app (or you) can override any of them in
sentra_config.json (repo root from source, %LOCALAPPDATA%\Sentra when installed).

Every value is validated on load: out-of-range numbers are clamped and values of the wrong
type fall back to the default, so a hand-edited or damaged file can never break the engine.
A file that isn't valid JSON is set aside (renamed) and the defaults are used."""
import json
import os
import time
from dataclasses import asdict, dataclass, fields

from .paths import CONFIG as DEFAULT_PATH


@dataclass
class Config:
    user: str = ""                   # the enrolled owner this PC is guarded for
    camera: int = 0
    fps: float = 4.0                 # frames analysed per second (CPU cost scales with this)
    max_faces: int = 3               # faces tracked at once (owner + onlookers)

    # identity scoring (BioHash similarity under the owner's key; ~0.5 = unrelated person)
    window: int = 6                  # embeddings averaged per score (sliding window)
    min_window: int = 3              # need at least this many fresh embeddings before a score is reported
    score_max_age_s: float = 3.0     # embeddings older than this never count towards a score
    owner_threshold: float = 0.69    # smoothed score >= this -> owner confirmed
    stranger_threshold: float = 0.66  # smoothed score < this -> looks like someone else (tuned on live traces)
    # swap check: while guarding, the eye region is compared with how the confirmed owner looked
    # earlier in this session (raw embedding cosine). One person stays above ~0.86 within a session;
    # two different people rarely reach 0.6 (research/swap_calibration.py). Below this for
    # swap_ticks new frames in a row -> someone else may have taken the seat without leaving
    # the frame, and the template score alone (a relative can reach 0.70+) is no longer trusted.
    swap_similarity: float = 0.80
    swap_ticks: int = 4
    recheck_margin: float = 0.08     # after a suspected swap: an unfamiliar face needs owner_threshold + this
    weak_match: float = 0.80         # a start check below this warns that the light is too poor to
                                     # tell the owner apart from lookalikes (relatives score ~0.70)
    min_iod_px: float = 45.0         # inter-ocular distance needed to score a face (closeness)
    onlooker_min_iod_px: float = 25.0  # smaller faces (far background) are ignored as onlookers
    # Only frames where the person faces the screen the way the owner normally does are scored.
    # A turned head or a sideways glance lowers the score of the real owner (~0.6) into the
    # stranger range, so such frames count as "present, not scored" instead.
    max_pitch_dev: float = 14.0      # degrees of nodding away from the owner's usual pose that still get scored
    max_yaw_dev: float = 15.0        # degrees of turning away that still get scored
    max_gaze_dev: float = 0.12       # eye movement (iris shift, in eye widths) from the owner's usual that still gets scored
    seat_similarity: float = 0.6     # face lost but seat still looks like it did with the owner -> occupied
    eyes_visible: float = 0.5        # eye region must look at least this much like the owner's usual one
                                     # (skin + eye shape, relative); less = covered (phone, hand) -> not scored

    # timers, in seconds
    away_s: float = 10.0             # no face and an empty-looking seat this long -> lock
    away_grace_s: float = 2.0        # face lost for less than this still shows "checking", not "away"
    stranger_s: float = 3.0          # "not the owner" this long -> lock
    unverified_s: float = 60.0       # owner not confirmed this long (face hidden or unclear) -> lock
    new_face_verify_s: float = 20.0  # a face that appears (or reappears) must be confirmed this fast
    resume_verify_s: float = 20.0    # after the PC wakes from sleep, the owner must be confirmed this fast
    onlooker_s: float = 1.5          # second face paying attention this long -> privacy shield
    onlooker_clear_s: float = 1.0    # second face gone this long -> shield off
    shield_snooze_s: float = 60.0    # clicking the shield hides it for this long
    shield_enabled: bool = True      # show the privacy shield when someone looks over your shoulder
    onlooker_sensitivity: int = 1    # 0 relaxed, 1 balanced, 2 strict (how readily a second face counts)

    # camera and engine health
    camera_timeout_s: float = 4.0    # no fresh frame this long -> camera problem
    camera_fault_lock_s: float = 20.0  # camera problem this long while guarding -> lock (fail safe)
    frozen_s: float = 6.0            # identical frames this long -> camera is frozen
    watchdog_s: float = 12.0         # engine silent this long -> it is treated as failed
    lock_confirm_s: float = 3.0      # Windows must report "locked" this soon after a lock request
    lock_retries: int = 3            # lock attempts before reporting that locking failed

    # liveness while guarding
    liveness_checks: bool = True     # ask for blinks when none have been seen for a long time
    liveness_window_s: float = 90.0  # owner seen this long without one natural blink -> blink challenge
    challenge_s: float = 8.0         # time allowed to do the requested blinks
    gaze_check: bool = True          # when confirming it's you: follow a moving dot after the blinks
                                     # (stops replayed videos, which blink but can't follow the dot);
                                     # while guarding: also when a face comes back or a new face appears
    return_check_s: float = 5.0      # seat empty at least this long, then a face -> dot challenge
    gaze_challenge_s: float = 12.0   # time allowed for the dot challenge while guarding (incl. get-ready)

    dry_run: bool = False            # log locks instead of locking (for tuning)
    trace: bool = False              # write the per-frame numbers to db/sentra_trace.csv (always on in dry run)

    def validate(self):
        """Clamp every number into a safe range and fix wrong types. Returns self."""
        d = Config()
        for f in fields(self):
            v, dv = getattr(self, f.name), getattr(d, f.name)
            if isinstance(dv, bool):
                ok = isinstance(v, bool)
            elif isinstance(dv, (int, float)):
                ok = isinstance(v, (int, float)) and not isinstance(v, bool) and v == v
                if ok:
                    v = type(dv)(v)
            else:
                ok = isinstance(v, type(dv))
            setattr(self, f.name, v if ok else dv)
        for name, (lo, hi) in RANGES.items():
            setattr(self, name, min(max(getattr(self, name), lo), hi))
        self.user = self.user[:32]
        self.min_window = min(self.min_window, self.window)
        if self.stranger_threshold > self.owner_threshold:    # keep the hysteresis gap the right way round
            self.stranger_threshold = self.owner_threshold
        return self

    @classmethod
    def load(cls, path=DEFAULT_PATH, **overrides):
        data = {}
        if path and os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                if not isinstance(data, dict):
                    raise ValueError("not an object")
            except (ValueError, OSError):
                data = {}
                try:                                          # keep the damaged file for inspection
                    os.replace(path, f"{path}.corrupt-{int(time.time())}")
                except OSError:
                    pass
        known = {f.name for f in fields(cls)}
        data = {k: v for k, v in data.items() if k in known}
        data.update({k: v for k, v in overrides.items() if v is not None})
        cfg = cls()
        for k, v in data.items():
            setattr(cfg, k, v)
        return cfg.validate()

    def to_dict(self):
        return asdict(self)

    def save(self, path=DEFAULT_PATH):
        """Write only the values that differ from the defaults, so future default changes apply.
        Written to a temporary file and moved into place, so a crash never leaves half a file."""
        default = Config()
        diff = {k: v for k, v in asdict(self).items() if getattr(default, k) != v}
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(diff, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)


RANGES = {
    "camera": (0, 9), "fps": (1.0, 15.0), "max_faces": (1, 6), "window": (2, 20), "min_window": (2, 20),
    "score_max_age_s": (1.0, 10.0), "owner_threshold": (0.55, 0.95), "stranger_threshold": (0.5, 0.9),
    "swap_similarity": (0.3, 0.99), "swap_ticks": (1, 20), "recheck_margin": (0.0, 0.3), "weak_match": (0.5, 0.95),
    "min_iod_px": (20.0, 200.0), "onlooker_min_iod_px": (10.0, 200.0), "max_pitch_dev": (5.0, 45.0), "max_gaze_dev": (0.03, 0.5),
    "max_yaw_dev": (5.0, 45.0), "seat_similarity": (0.2, 0.98), "eyes_visible": (0.1, 0.9),
    "away_s": (3.0, 300.0), "away_grace_s": (0.5, 10.0), "stranger_s": (1.0, 30.0), "unverified_s": (10.0, 600.0), "new_face_verify_s": (5.0, 600.0),
    "resume_verify_s": (5.0, 120.0), "onlooker_s": (0.5, 10.0), "onlooker_clear_s": (0.3, 10.0),
    "shield_snooze_s": (5.0, 600.0), "onlooker_sensitivity": (0, 2), "camera_timeout_s": (1.5, 30.0),
    "camera_fault_lock_s": (5.0, 120.0), "frozen_s": (2.0, 60.0), "watchdog_s": (4.0, 60.0),
    "lock_confirm_s": (1.0, 10.0), "lock_retries": (1, 5), "liveness_window_s": (30.0, 900.0),
    "challenge_s": (4.0, 20.0),
}
