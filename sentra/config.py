"""Sentra settings. Defaults live here; override any of them in sentra_config.json at the repo root."""
import json
import os
from dataclasses import asdict, dataclass, fields

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DEFAULT_PATH = os.path.join(ROOT, "sentra_config.json")


@dataclass
class Config:
    camera: int = 0
    fps: float = 4.0                 # frames analysed per second (CPU cost scales with this)
    max_faces: int = 3               # faces tracked at once (owner + onlookers)

    # identity scoring (BioHash similarity under the owner's key; ~0.5 = unrelated person)
    window: int = 6                  # embeddings averaged per score (sliding window)
    min_window: int = 3              # need at least this many before a score is reported
    owner_threshold: float = 0.69    # smoothed score >= this -> owner confirmed
    stranger_threshold: float = 0.60  # smoothed score < this -> looks like someone else
    min_iod_px: float = 45.0         # inter-ocular distance needed to score a face (closeness)
    onlooker_min_iod_px: float = 25.0  # smaller faces (far background) are ignored as onlookers
    max_pitch_dev: float = 20.0      # degrees of nodding away from the owner's usual pose that still get scored
    max_yaw_dev: float = 25.0        # degrees of turning away that still get scored
    seat_similarity: float = 0.5     # face lost but seat still looks like it did with the owner -> occupied

    # timers, in seconds
    away_s: float = 10.0             # no face and an empty-looking seat this long -> lock
    stranger_s: float = 3.0          # "not the owner" this long -> lock
    unverified_s: float = 60.0       # owner not confirmed this long (face hidden or unclear) -> lock
    onlooker_s: float = 1.5          # second face this long -> privacy shield
    onlooker_clear_s: float = 1.0    # second face gone this long -> shield off
    shield_snooze_s: float = 60.0    # clicking the shield hides it for this long

    dry_run: bool = False            # log locks instead of locking (for tuning)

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
