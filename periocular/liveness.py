"""Challenge-response blink liveness detection from the eye aspect ratio (EAR).

The system asks for a random number of blinks (1-3) inside a time window.
A printed photo or a static screen image cannot blink, and a pre-recorded video
is unlikely to blink exactly the requested number of times inside the window.
"""
import random

import numpy as np


class BlinkCounter:
    """Adaptive-threshold blink detector: a blink = EAR drops below 70% of the person's own
    open-eye EAR for 2-12 consecutive frames (~65-400 ms at 30 fps), then recovers.
    Requiring >= 2 frames rejects one-frame landmark jitter on photos/screens."""

    def __init__(self, close_ratio=0.70, min_frames=2, max_frames=12):
        self.close_ratio, self.min_f, self.max_f = close_ratio, min_frames, max_frames
        self.reset()

    def reset(self):
        self.hist, self.closed_for, self.blinks = [], 0, 0

    @property
    def open_ear(self):
        return float(np.percentile(self.hist[-60:], 80)) if len(self.hist) >= 5 else None

    def update(self, ear):
        base = self.open_ear
        self.hist.append(float(ear))
        if base is None:
            return self.blinks
        if ear < self.close_ratio * base:
            self.closed_for += 1
        else:
            if self.min_f <= self.closed_for <= self.max_f:
                self.blinks += 1
            self.closed_for = 0
        return self.blinks


class BlinkChallenge:
    def __init__(self, window_s=6.0, rng=None):
        rng = rng or random.SystemRandom()
        self.required = int(rng.integers(1, 4)) if hasattr(rng, "integers") else rng.randint(1, 3)
        self.window_s = window_s
        self.counter = BlinkCounter()
        self.t0 = None

    def update(self, ear, t):
        if self.t0 is None:
            self.t0 = t
        self.counter.update(ear)
        return self.status(t)

    def status(self, t):
        n = self.counter.blinks
        if n > self.required + 1:
            return "fail"
        if self.t0 is not None and t - self.t0 >= self.window_s:
            return "pass" if n == self.required else "fail"
        return "running"


def gaze_follow(gz, stim, max_lag=15):
    """How well the eyes followed an on-screen dot: mean of (-corr_x, corr_y) between the dot
    position and the measured gaze, at the best delay of 0..max_lag frames. The webcam image is
    mirrored, so following horizontally gives a negative x correlation. ~0.7-0.9 for a person
    following the dot, ~0.1-0.25 for a photo or a replayed video. NaN if the eyes were seen in
    fewer than 80% of the frames."""
    gz, stim = np.asarray(gz, float).reshape(-1, 2), np.asarray(stim, float).reshape(-1, 2)
    ok = np.isfinite(gz).all(1) & np.isfinite(stim).all(1)
    if len(ok) == 0 or ok.mean() < 0.8 or ok.sum() < 30:
        return float("nan")
    g, s = gz[ok], stim[ok]
    best = -np.inf
    for lag in range(0, max_lag + 1):
        a, b = (g[lag:], s[:len(s) - lag]) if lag else (g, s)
        if min(np.std(a[:, 0]), np.std(a[:, 1])) < 1e-9 or min(np.std(b[:, 0]), np.std(b[:, 1])) < 1e-6:
            continue
        cx, cy = np.corrcoef(a[:, 0], b[:, 0])[0, 1], np.corrcoef(a[:, 1], b[:, 1])[0, 1]
        best = max(best, (-cx + cy) / 2)
    return float(best) if np.isfinite(best) else float("nan")


class GazeChallenge:
    """Challenge-response against replayed video: a dot jumps between n_targets random places on
    the screen (secure random, so a recording can't anticipate them) and the eyes must follow.
    position(t) says where to draw the dot; update() records the measured gaze."""

    def __init__(self, seconds=6.0, n_targets=5, threshold=0.5, rng=None, lead=0.0):
        """lead: seconds the first dot is shown ("get ready") before measuring starts."""
        rng = rng or random.SystemRandom()
        self.seconds, self.threshold, self.lead = seconds, threshold, lead
        self.targets = []
        while len(self.targets) < n_targets:
            p = (rng.uniform(0.12, 0.88), rng.uniform(0.15, 0.85))
            if not self.targets or np.hypot(p[0] - self.targets[-1][0], p[1] - self.targets[-1][1]) >= 0.35:
                self.targets.append(p)
        self.t0 = None
        self.gz, self.stim = [], []
        self.score = None

    def start(self, t):
        """Show the first dot now; measuring starts `lead` seconds later."""
        self.t0 = t + self.lead

    def ready(self, t):
        """True during the get-ready lead-in."""
        return self.t0 is not None and t < self.t0

    def position(self, t):
        if self.t0 is None:
            self.start(t)
        k = int((t - self.t0) / (self.seconds / len(self.targets)))
        return self.targets[min(max(k, 0), len(self.targets) - 1)]

    def update(self, gaze_xy, t):
        """gaze_xy: (horizontal, vertical) from detect.gaze, or None when the eyes weren't found."""
        if self.t0 is None:
            self.start(t)
        if t < self.t0:                                    # still getting ready
            return "running"
        self.stim.append(self.position(t))
        self.gz.append(gaze_xy if gaze_xy is not None else (np.nan, np.nan))
        return self.status(t)

    def status(self, t):
        if self.t0 is None or t - self.t0 < self.seconds:
            return "running"
        if self.score is None:
            s = gaze_follow(self.gz, self.stim)
            self.score = s if np.isfinite(s) else 0.0
        return "pass" if self.score >= self.threshold else "fail"
