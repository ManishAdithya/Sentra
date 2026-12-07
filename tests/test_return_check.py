"""While guarding: a face that comes back after the seat was empty, or a different face, must
follow the dot. Catches a phone replaying a video of the owner, held up after they leave."""
import os
import random
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from sentra.config import Config  # noqa: E402
from sentra.monitor import Observation, PresenceMonitor, State  # noqa: E402

CFG = Config(fps=4, owner_threshold=0.69, stranger_threshold=0.60, away_s=10, stranger_s=3, unverified_s=45,
             liveness_checks=False, gaze_check=True, return_check_s=5.0, gaze_challenge_s=12.0)
OWNER = 0.80


def run(m, frames, t0=0.0, dt=0.25, changed_at=()):
    out, t = [], t0
    for k, (primary, score) in enumerate(frames):
        ob = Observation(t, primary, score, identity_changed=k in changed_at)
        out += [(t, a) for a in m.step(ob)]
        t += dt
    return out, t


def kinds(acts):
    return [(a.kind, a.reason) for _, a in acts]


def test_back_after_leaving_must_follow_the_dot():
    m = PresenceMonitor(CFG, 0.0)
    _, t = run(m, [(True, OWNER)] * 80)                      # 20 s at the desk (past the arming grace)
    _, t = run(m, [(False, None)] * 28, t0=t)                # 7 s away: not yet locked
    acts, t = run(m, [(True, OWNER)] * 8, t0=t)              # "the owner's face" again: owner or a video?
    assert kinds(acts) == [("gaze_challenge", "returned")]
    assert m.state == State.CHALLENGE and m.in_challenge    # a matching face doesn't count meanwhile
    m.challenge_passed(t)                                    # the engine saw the eyes follow the dot
    acts, _ = run(m, [(True, OWNER)] * 8, t0=t)
    assert acts == [] and m.state == State.OWNER


def test_a_replay_that_cannot_follow_is_locked():
    m = PresenceMonitor(CFG, 0.0)
    _, t = run(m, [(True, OWNER)] * 80)
    _, t = run(m, [(False, None)] * 28, t0=t)
    acts, t = run(m, [(True, OWNER)] * 4, t0=t)
    m.challenge_failed(t)                                    # the eyes didn't follow
    acts, _ = run(m, [(True, OWNER)] * 2, t0=t)
    assert kinds(acts) == [("lock", "liveness")]
    m2 = PresenceMonitor(CFG, 0.0)                           # or nobody answers before the time limit
    _, t = run(m2, [(True, OWNER)] * 80)
    _, t = run(m2, [(False, None)] * 28, t0=t)
    acts, _ = run(m2, [(True, OWNER)] * 60, t0=t)
    assert kinds(acts) == [("gaze_challenge", "returned"), ("lock", "liveness")]


def test_glancing_away_or_head_down_does_not_trigger_it():
    m = PresenceMonitor(CFG, 0.0)
    _, t = run(m, [(True, OWNER)] * 80)
    acts, t = run(m, [(False, None)] * 8 + [(True, OWNER)] * 8, t0=t)          # 2 s out of view
    assert acts == []
    acts, _ = run(m, [(True, OWNER)] * 4, t0=t)
    assert acts == []


def test_a_new_face_must_follow_the_dot_but_not_right_after_arming():
    m = PresenceMonitor(CFG, 0.0)
    acts, t = run(m, [(True, OWNER)] * 8, changed_at={0})   # the person who just armed
    assert acts == []
    acts, _ = run(m, [(True, OWNER)] * 80, t0=t, changed_at={60})
    assert ("gaze_challenge", "new face") in kinds(acts)


def test_off_switch():
    m = PresenceMonitor(Config(**{**CFG.__dict__, "gaze_check": False}), 0.0)
    _, t = run(m, [(True, OWNER)] * 80)
    _, t = run(m, [(False, None)] * 28, t0=t)
    acts, _ = run(m, [(True, OWNER)] * 8, t0=t)
    assert acts == []


def test_engine_passes_the_dot_with_following_eyes_only():
    """The engine side: gaze fed frame by frame decides the challenge; blinks don't count."""
    from sentra.engine import Engine
    from periocular.liveness import GazeChallenge
    e = Engine.__new__(Engine)
    e.monitor = PresenceMonitor(CFG, 0.0)
    e.monitor.challenge_until = 100.0
    e.rng, e.events, e.logged = random.Random(1), [], []
    e.on_event = lambda k, p: e.events.append(k)
    e._log = lambda **kw: e.logged.append(kw)
    e._start_gaze_challenge(10.0, "returned")
    ch, t, hist = e.gaze_ch, 10.0, []
    r = np.random.default_rng(0)
    while e.gaze_ch is not None:
        d = ch.position(t)
        hist.append(d)
        lagged = hist[max(0, len(hist) - 3)]
        e.gaze = (-0.12 * (lagged[0] - 0.5) + r.normal(0, 0.004), 0.08 * (lagged[1] - 0.5) + r.normal(0, 0.004))
        e._gaze_tick(t)
        t += 1 / 12
    assert not e.monitor.in_challenge and e.logged[-1]["event"] == "gaze_passed"
    assert e.events == ["gaze_challenge", "challenge_done"]
    assert isinstance(ch, GazeChallenge) and ch.score > 0.5

    e.monitor.challenge_until, e.events, e.logged = 200.0, [], []
    e._start_gaze_challenge(150.0, "returned")
    t = 150.0
    while e.gaze_ch is not None:                              # a replay: eyes on their own schedule
        e.gaze = (0.03 * np.sin(1.7 * t), 0.02 * np.cos(0.9 * t))
        e._gaze_tick(t)
        t += 1 / 12
    assert e.logged[-1]["event"] == "gaze_failed" and e.monitor.challenge_until <= t
