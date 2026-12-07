"""The eye-movement (gaze) challenge used when confirming it's you."""
import os
import random
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from periocular import session as sess  # noqa: E402
from periocular.liveness import GazeChallenge  # noqa: E402


def run(ch, eyes, fps=28):
    """Feed the challenge `fps` frames a second; eyes(t, dot) -> measured gaze or None."""
    t, st, hist = 0.0, "running", []
    while st == "running":
        dot = ch.position(t)
        hist.append(dot)
        st = ch.update(eyes(t, dot, hist), t)
        t += 1 / fps
    return st


def follower(delay_frames=5, noise=0.004, seed=0):
    r = np.random.default_rng(seed)

    def eyes(t, dot, hist):
        d = hist[max(0, len(hist) - 1 - delay_frames)]                # eyes arrive a little later
        return (-0.12 * (d[0] - 0.5) + r.normal(0, noise), 0.08 * (d[1] - 0.5) + r.normal(0, noise))
    return eyes


def test_targets_are_random_and_spread():
    a, b = GazeChallenge(rng=random.Random(1)), GazeChallenge(rng=random.Random(2))
    assert a.targets != b.targets and len(a.targets) == 5
    assert all(np.hypot(p[0] - q[0], p[1] - q[1]) >= 0.35 for p, q in zip(a.targets, a.targets[1:]))
    assert a.position(0.0) == a.targets[0] and a.position(5.99) == a.targets[-1]


def test_live_eyes_pass_and_replays_fail():
    assert run(GazeChallenge(rng=random.Random(3)), follower()) == "pass"
    r = np.random.default_rng(4)
    replay = lambda t, dot, h: (0.03 * np.sin(1.7 * t), 0.02 * np.cos(0.9 * t) + r.normal(0, 0.003))  # noqa: E731
    ch = GazeChallenge(rng=random.Random(3))
    assert run(ch, replay) == "fail" and ch.score < 0.5
    photo = lambda t, dot, h: (0.01 + r.normal(0, 0.002), -0.05 + r.normal(0, 0.002))  # noqa: E731
    assert run(GazeChallenge(rng=random.Random(5)), photo) == "fail"
    assert run(GazeChallenge(rng=random.Random(6)), lambda t, d, h: None) == "fail"   # eyes never seen


def bare_session(mode="verify", gaze_check=True, frames=5):
    s = sess.Session.__new__(sess.Session)
    s.gaze_check, s.mode, s.frames, s.frames2 = gaze_check, mode, [0] * frames, []
    s.gaze_ch, s.failed_step, s.switch_t = None, None, None
    return s


def test_session_runs_gaze_after_blinks_only_when_they_pass():
    s = bare_session()
    out = {}
    s._after_blinks("pass", 1.0, out)
    assert s.phase == "gaze" and "dot" in out
    s._after_gaze("fail", 8.0)
    assert not s.live and s.failed_step == "gaze" and s.phase == "compute"

    s = bare_session()
    s._after_blinks("fail", 1.0, {})
    assert s.phase == "compute" and s.failed_step == "blink" and s.gaze_ch is None

    s = bare_session(gaze_check=False)
    s._after_blinks("pass", 1.0, {})
    assert s.phase == "compute" and s.live

    s = bare_session(mode="add_look")
    s._after_blinks("pass", 1.0, {})
    s._after_gaze("pass", 8.0)
    assert s.live and s.phase == "switch"                              # then on to the new look
