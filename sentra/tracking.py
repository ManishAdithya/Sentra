"""Lightweight multi-face tracking for the guard loop.

MediaPipe returns the faces of each frame in no particular order. The tracker links them over
time by box overlap and centre distance, so the engine knows *who* each face is from frame to
frame:

  * the primary track is the person being scored. It stays the same person while they move,
    and only changes when that face is gone (beyond a short coast) or another face is clearly
    and persistently closer. Every change is reported, so scores never carry over to someone else.
  * every other track gets an attention estimate for the privacy shield: facing the camera
    (head yaw), close enough relative to the owner, moving slowly, and doing so for a while.
    Someone walking past or sitting nearby facing elsewhere doesn't build attention.

Gaze is approximated by head pose: a webcam can't tell where someone's eyes are pointing
precisely, and people outside the camera's view are invisible to it."""
import math
from dataclasses import dataclass, field

import numpy as np

from periocular.detect import eye_centers

# per sensitivity (0 relaxed, 1 balanced, 2 strict): max |yaw| for "facing the screen",
# min size relative to the owner's face, attention needed to count as an onlooker
ONLOOKER_PROFILES = [(22.0, 0.45, 0.65), (32.0, 0.33, 0.5), (45.0, 0.22, 0.35)]


def iod(pts):
    r, l = eye_centers(pts)
    return float(np.linalg.norm(l - r))


def box(pts):
    x0, y0 = pts.min(0)
    x1, y1 = pts.max(0)
    return float(x0), float(y0), float(x1), float(y1)


def overlap(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


@dataclass
class Track:
    id: int
    pts: np.ndarray
    pose: object
    t_first: float
    t_seen: float
    iod: float = 0.0
    box: tuple = (0, 0, 0, 0)
    speed: float = 0.0               # centre speed in face-widths (IOD) per second
    attention: float = 0.0           # 0..1, smoothed "looking at the screen"
    closer_since: float = None       # (non-primary) clearly closer than the primary since
    hits: int = 1
    missing: bool = False
    extra: dict = field(default_factory=dict)

    @property
    def center(self):
        return ((self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2)


class FaceTracker:
    def __init__(self, coast_s=1.0, switch_ratio=1.35, switch_s=1.0, min_overlap=0.25):
        self.coast_s, self.switch_ratio, self.switch_s, self.min_overlap = coast_s, switch_ratio, switch_s, min_overlap
        self.tracks = {}
        self.primary = None
        self.next_id = 1
        self.changed = False          # primary changed on the last update

    def reset(self):
        self.tracks.clear()
        self.primary = None
        self.changed = False

    def update(self, faces, poses, t):
        """faces: list of (N, 2) landmark arrays; poses: matching (pitch, yaw) or None.
        Returns the primary Track (or None). self.changed tells whether it is a new person."""
        dets = [(f, p, box(f), iod(f)) for f, p in zip(faces, poses)]
        live = [tr for tr in self.tracks.values()]
        pairs = []
        for i, (f, p, b, d) in enumerate(dets):
            for tr in live:
                ov = overlap(b, tr.box)
                cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
                dist = math.hypot(cx - tr.center[0], cy - tr.center[1]) / max(tr.iod, 1.0)
                if ov >= self.min_overlap or dist < 0.8:
                    pairs.append((ov - 0.1 * dist, i, tr.id))
        pairs.sort(reverse=True)
        used_d, used_t = set(), set()
        for _, i, tid in pairs:
            if i in used_d or tid in used_t:
                continue
            used_d.add(i)
            used_t.add(tid)
            self._refresh(self.tracks[tid], dets[i], t)
        # The primary face hidden for a moment (a hand rubbing the eyes, a sneeze, a tissue) and back
        # as the only face: the same person, even if the head moved. A different person taking
        # the seat this quickly is the engine's swap check's job, not the tracker's.
        prim = self.tracks.get(self.primary)
        free = [i for i in range(len(dets)) if i not in used_d]
        if prim is not None and self.primary not in used_t and len(dets) == 1 and free                 and len(self.tracks) == 1:
            used_d.add(free[0])
            used_t.add(prim.id)
            self._refresh(prim, dets[free[0]], t)
        for i, det in enumerate(dets):
            if i not in used_d:
                tr = Track(self.next_id, det[0], det[1], t, t, det[3], det[2])
                self.tracks[tr.id] = tr
                self.next_id += 1
        for tid, tr in list(self.tracks.items()):
            tr.missing = tid not in used_t and tr.t_seen < t
            if tr.missing and t - tr.t_seen > self.coast_s:
                del self.tracks[tid]
        return self._choose_primary(t)

    def _refresh(self, tr, det, t):
        f, p, b, d = det
        dt = max(t - tr.t_seen, 1e-3)
        c0 = tr.center
        tr.pts, tr.pose, tr.box, tr.iod = f, p, b, d
        c1 = tr.center
        inst = math.hypot(c1[0] - c0[0], c1[1] - c0[1]) / max(d, 1.0) / dt
        tr.speed = inst if tr.hits == 1 else 0.6 * tr.speed + 0.4 * inst
        tr.t_seen, tr.hits = t, tr.hits + 1

    def _choose_primary(self, t):
        prev = self.primary
        present = {tid: tr for tid, tr in self.tracks.items() if not tr.missing}
        cur = self.tracks.get(prev)
        if cur is not None and not cur.missing:
            # someone else clearly and persistently closer takes over (they sat down in front)
            for tr in present.values():
                if tr.id == cur.id:
                    continue
                if tr.iod >= self.switch_ratio * cur.iod:
                    tr.closer_since = tr.closer_since if tr.closer_since is not None else t
                    if t - tr.closer_since >= self.switch_s:
                        cur = tr
                        break
                else:
                    tr.closer_since = None
        elif cur is not None and cur.missing:
            # the primary dropped out for a moment: keep it (coasting) unless nobody else is there
            if present:
                cur = max(present.values(), key=lambda tr: tr.iod)
        else:
            cur = max(present.values(), key=lambda tr: tr.iod) if present else None
        self.primary = cur.id if cur is not None else None
        self.changed = self.primary is not None and self.primary != prev
        if self.changed:
            for tr in self.tracks.values():
                tr.closer_since = None
        return cur if cur is not None and not cur.missing else None

    def onlookers(self, t, dt, min_iod_px, sensitivity=1):
        """Update each non-primary track's attention and return the number of tracks that count
        as someone looking at the screen."""
        max_yaw, rel_size, need = ONLOOKER_PROFILES[int(min(max(sensitivity, 0), 2))]
        prim = self.tracks.get(self.primary)
        ref = prim.iod if prim is not None else None
        k = 1 - math.exp(-max(dt, 0.0) / 0.8)
        n = 0
        for tr in self.tracks.values():
            if tr.id == self.primary:
                continue
            if tr.missing:
                tr.attention *= 1 - k
                continue
            yaw = abs(tr.pose[1]) if tr.pose is not None else 0.0
            facing = yaw <= max_yaw
            close = tr.iod >= min_iod_px and (ref is None or tr.iod >= rel_size * ref)
            steady = tr.speed <= 1.5
            x = 1.0 if (facing and close and steady) else 0.0
            tr.attention += (x - tr.attention) * k
            if tr.attention >= need and t - tr.t_first >= 0.5:
                n += 1
        return n
