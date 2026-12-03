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
