"""Liveness cues on synthetic signals: pulse, flatness, gaze following."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from research import liveness_cues as lc  # noqa: E402
from research.recorder import gaze_target  # noqa: E402


def test_pulse_found_in_skin_colour_and_not_in_noise():
    rng = np.random.default_rng(0)
    t = np.cumsum(rng.uniform(0.03, 0.04, 400))                     # ~28 fps with jitter, ~14 s
    beat = 0.004 * np.sin(2 * np.pi * 1.2 * t)                      # 72 bpm, mostly in green
    skin = np.stack([150 * (1 + 0.3 * beat), 110 * (1 + beat), 90 * (1 + 0.5 * beat)], 1)
    rgb3 = np.stack([skin + rng.normal(0, 0.05, skin.shape) for _ in range(3)], 1)
    c = lc.pulse_cue(t, rgb3)
    assert abs(c["pulse_bpm"] - 72) <= 3 and c["pulse_snr"] > 3 and c["pulse_spread"] <= 3
    flat = np.stack([np.stack([np.full_like(t, v) for v in (150, 110, 90)], 1) + rng.normal(0, 0.3, (len(t), 3))
                     for _ in range(3)], 1)
    assert lc.pulse_cue(t, flat)["pulse_snr"] < c["pulse_snr"] - 3


def head(yaw_deg, shift):
    """2-D landmarks of a 3-D head turned by yaw (parallax) or of a flat picture of it."""
    rng = np.random.default_rng(1)
    P = rng.uniform(-1, 1, (478, 3)) * [50, 60, 0]
    P[:, 2] = 40 * np.exp(-(P[:, 0] ** 2 + P[:, 1] ** 2) / 2000)    # nose sticks out
    a = np.radians(yaw_deg)
    R = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])
    Q = P @ R.T
    return Q[:, :2] + [320 + shift, 240]


def test_flat_picture_moves_like_a_plane():
    live = np.stack([head(8 * np.sin(k / 5), 0) for k in range(40)])
    photo = np.stack([head(0, 0) * (1 + 0.01 * np.sin(k / 5)) + [5 * np.sin(k / 4), 0] for k in range(40)])
    iod = np.full(40, 60.0)
    p_live, n_live = lc.planarity(live, iod)
    p_photo, n_photo = lc.planarity(photo, iod)
    assert n_live and n_photo and p_live > 5 * p_photo
    still = np.stack([head(0, 0)] * 40)
    assert np.isnan(lc.planarity(still, iod)[0])                    # no movement, no evidence


def test_gaze_following():
    t = np.arange(0, 10, 1 / 30)
    stim = np.array([gaze_target(x + 18, 30) for x in t])        # smooth pursuit part
    follow = np.c_[-0.1 * (stim[:, 0] - 0.5), 0.08 * (stim[:, 1] - 0.5)]     # mirrored image
    follow = np.roll(follow, 6, axis=0) + np.random.default_rng(2).normal(0, 0.003, follow.shape)
    assert lc.gaze_follow(follow, stim) > 0.8
    replay = np.c_[0.02 * np.sin(t * 1.3), 0.02 * np.cos(t * 0.7)]  # eyes moving on their own schedule
    assert lc.gaze_follow(replay, stim) < 0.3
    assert np.isnan(lc.gaze_follow(follow, np.full_like(stim, np.nan)))
