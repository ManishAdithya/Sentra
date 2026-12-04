"""Sentra settings. Defaults live here; the app (or you) can override any of them in
sentra_config.json (repo root from source, %LOCALAPPDATA%\Sentra when installed)."""
import json
import os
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
    min_window: int = 3              # need at least this many before a score is reported
    owner_threshold: float = 0.69    # smoothed score >= this -> owner confirmed
    stranger_threshold: float = 0.66  # smoothed score < this -> looks like someone else (tuned on live traces)
    min_iod_px: float = 45.0         # inter-ocular distance needed to score a face (closeness)
    onlooker_min_iod_px: float = 25.0  # smaller faces (far background) are ignored as onlookers
    max_pitch_dev: float = 20.0      # degrees of nodding away from the owner's usual pose that still get scored
    max_yaw_dev: float = 25.0        # degrees of turning away that still get scored
    seat_similarity: float = 0.6     # face lost but seat still looks like it did with the owner -> occupied
    eyes_visible: float = 0.5        # eye region must look at least this much like the owner's usual one
                                     # (skin + eye shape, relative); less = covered (phone, hand) -> not scored

    # timers, in seconds
    away_s: float = 10.0             # no face and an empty-looking seat this long -> lock
    away_grace_s: float = 2.0        # face lost for less than this still shows "checking", not "away"
    stranger_s: float = 3.0          # "not the owner" this long -> lock
    unverified_s: float = 60.0       # owner not confirmed this long (face hidden or unclear) -> lock
    onlooker_s: float = 1.5          # second face this long -> privacy shield
    onlooker_clear_s: float = 1.0    # second face gone this long -> shield off
    shield_snooze_s: float = 60.0    # clicking the shield hides it for this long
    shield_enabled: bool = True      # show the privacy shield when someone looks over your shoulder

    dry_run: bool = False            # log locks instead of locking (for tuning)
    trace: bool = False              # write the per-frame numbers to db/sentra_trace.csv (always on in dry run)

    @classmethod
    def load(cls, path=DEFAULT_PATH, **overrides):
        data = {}
        if path and os.path.exists(path):
            with open(path) as f:
                data = json.load(f)
        known = {f.name for f in fields(cls)}
        data = {k: v for k, v in data.items() if k in known}
        data.update({k: v for k, v in overrides.items() if v is not None})
        return cls(**data)

    def to_dict(self):
        return asdict(self)

    def save(self, path=DEFAULT_PATH):
        """Write only the values that differ from the defaults, so future default changes apply."""
        default = Config()
        diff = {k: v for k, v in asdict(self).items() if getattr(default, k) != v}
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump(diff, f, indent=2)
