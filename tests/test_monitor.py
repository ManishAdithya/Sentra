"""Unit tests for the presence state machine and the owner scorer (no camera or models needed).

    python -m pytest tests -q
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sentra.config import Config
from sentra.monitor import Observation, PresenceMonitor, State

CFG = Config(fps=4, owner_threshold=0.69, stranger_threshold=0.60, away_s=10, stranger_s=3, unverified_s=45, onlooker_s=1.5, onlooker_clear_s=1.0,
             liveness_checks=False, gaze_check=False)   # liveness: test_hardening.py, test_return_check.py
OWNER, STRANGER, MID = 0.80, 0.50, 0.65


def run(mon, frames, dt=0.25, t0=0.0):
    """frames: list of (primary, score, onlookers). Returns [(t, action)]."""
    out, t = [], t0
    for primary, score, onl in frames:
        out += [(t, a) for a in mon.step(Observation(t, primary, score, onl))]
        t += dt
    return out, t


def kinds(acts):
    return [(a.kind, a.reason) for _, a in acts]


def test_owner_present_never_locks():
    m = PresenceMonitor(CFG, 0.0)
    acts, _ = run(m, [(True, OWNER, 0)] * 400)       # 100 s
    assert acts == [] and m.state == State.OWNER


def test_away_locks_after_away_s():
    m = PresenceMonitor(CFG, 0.0)
    acts, t = run(m, [(True, OWNER, 0)] * 8)
    acts, _ = run(m, [(False, None, 0)] * 60, t0=t)
    assert kinds(acts) == [("lock", "away")]
    assert abs(acts[0][0] - t - CFG.away_s) < 0.3
    assert m.state == State.LOCKING                    # requested; LOCKED only once Windows confirms
    m.mark_locked()
    assert m.state == State.LOCKED


def test_short_absence_does_not_lock():
    m = PresenceMonitor(CFG, 0.0)
    frames = [(True, OWNER, 0)] * 8 + [(False, None, 0)] * 20 + [(True, OWNER, 0)] * 100
    acts, _ = run(m, frames)
    assert acts == []


def test_stranger_locks_after_stranger_s():
    m = PresenceMonitor(CFG, 0.0)
    acts, t = run(m, [(True, OWNER, 0)] * 8)
    acts, _ = run(m, [(True, STRANGER, 0)] * 40, t0=t)
    assert kinds(acts) == [("lock", "stranger")]
    assert abs(acts[0][0] - t - CFG.stranger_s) < 0.3


def test_stranger_timer_survives_unscoreable_frames():
    """Blinking or looking away (score None / in-between) must not reset the stranger timer."""
    m = PresenceMonitor(CFG, 0.0)
    pattern = [(True, STRANGER, 0), (True, None, 0), (True, MID, 0)] * 10
    acts, _ = run(m, pattern)
    assert kinds(acts) == [("lock", "stranger")]


def test_owner_confirmation_resets_stranger_timer():
    m = PresenceMonitor(CFG, 0.0)
    pattern = ([(True, STRANGER, 0)] * 8 + [(True, OWNER, 0)]) * 10     # 2 s stranger, then owner
    acts, _ = run(m, pattern)
    assert acts == []


def test_never_confirmed_locks_as_unverified():
    m = PresenceMonitor(CFG, 0.0)
    acts, _ = run(m, [(True, MID, 0)] * 400)
    assert kinds(acts) == [("lock", "unverified")]
    assert abs(acts[0][0] - CFG.unverified_s) < 0.3


def test_onlooker_shield_on_and_off():
    m = PresenceMonitor(CFG, 0.0)
    frames = [(True, OWNER, 0)] * 4 + [(True, OWNER, 1)] * 12 + [(True, OWNER, 0)] * 8
    acts, _ = run(m, frames)
    assert kinds(acts) == [("shield_on", "onlooker"), ("shield_off", "")]
    on_t, off_t = acts[0][0], acts[1][0]
    assert abs(on_t - (1.0 + CFG.onlooker_s)) < 0.3
    assert abs(off_t - (4.0 + CFG.onlooker_clear_s)) < 0.3


def test_no_shield_for_a_stranger_and_shield_drops_on_lock():
    m = PresenceMonitor(CFG, 0.0)
    acts, t = run(m, [(True, OWNER, 1)] * 10)
    assert kinds(acts) == [("shield_on", "onlooker")]
    acts, _ = run(m, [(False, None, 0)] * 60, t0=t)
    assert kinds(acts) == [("shield_off", ""), ("lock", "away")]


def test_locked_and_paused_are_inert_until_resume():
    m = PresenceMonitor(CFG, 0.0)
    m.mark_locked()
    acts, t = run(m, [(False, None, 0)] * 100)
    assert acts == []
    m.resume(t)
    acts, _ = run(m, [(True, OWNER, 0)] * 10, t0=t)
    assert acts == [] and m.state == State.OWNER
    m.pause()
    acts, _ = run(m, [(True, STRANGER, 0)] * 100)
    assert acts == []


def test_scorer_window_and_reset():
    from sentra.scorer import OwnerScorer
    from periocular import biohash as bh

    rng = np.random.default_rng(0)
    dim, seed = 32, 1234
    owner = rng.standard_normal(dim)
    owner /= np.linalg.norm(owner)
    tmpl = bh.to_hex(bh.biohash(owner, seed))
    s = OwnerScorer(tmpl, bh.N_BITS, seed, dim, window=6, min_window=3)

    s.add(owner + 0.05 * rng.standard_normal(dim))
    s.add(owner + 0.05 * rng.standard_normal(dim))
    assert s.score() is None                          # window not full enough yet
    s.add(owner + 0.05 * rng.standard_normal(dim))
    assert s.score() > 0.9

    s.reset()
    other = rng.standard_normal(dim)
    for _ in range(6):
        s.add(other + 0.05 * rng.standard_normal(dim))
    assert 0.35 < s.score() < 0.65                    # unrelated person ~ 0.5


def test_occupied_seat_without_face_does_not_count_as_away():
    """Head down at a phone: the face is lost but the seat still looks occupied -> no away lock."""
    m = PresenceMonitor(CFG, 0.0)
    acts, t = run(m, [(True, OWNER, 0)] * 8)
    frames = [Observation(t + i * 0.25, False, None, 0, occupied=(i % 3 != 0)) for i in range(int(30 / 0.25))]
    acts = [a for ob in frames for a in m.step(ob)]
    assert acts == [] and m.state != State.LOCKED


def test_empty_seat_starts_away_timer():
    m = PresenceMonitor(CFG, 0.0)
    acts, t = run(m, [(True, OWNER, 0)] * 8)
    obs = [Observation(t + i * 0.25, False, None, 0, occupied=True) for i in range(20)]
    t2 = t + 20 * 0.25
    obs += [Observation(t2 + i * 0.25, False, None, 0, occupied=False) for i in range(60)]
    acts = [(ob.t, a) for ob in obs for a in m.step(ob)]
    assert kinds(acts) == [("lock", "away")]
    assert abs(acts[0][0] - t2 - CFG.away_s) < 0.3


def test_occupied_seat_cannot_keep_screen_open_forever():
    """Someone sitting with their face hidden is locked once the owner has not
    been confirmed for unverified_s."""
    m = PresenceMonitor(CFG, 0.0)
    obs = [Observation(i * 0.25, False, None, 0, occupied=True) for i in range(400)]
    acts = [(ob.t, a) for ob in obs for a in m.step(ob)]
    assert kinds(acts) == [("lock", "unverified")]
    assert abs(acts[0][0] - CFG.unverified_s) < 0.3


def test_brief_face_loss_shows_checking_not_away():
    m = PresenceMonitor(CFG, 0.0)
    _, t = run(m, [(True, OWNER, 0)] * 8)
    run(m, [(False, None, 0)] * 4, t0=t)                     # 1 s without a face
    assert m.state == State.CHECKING
    run(m, [(False, None, 0)] * 6, t0=t + 1.0)               # 2.5 s
    assert m.state == State.AWAY


def test_occupied_seat_never_shows_away():
    m = PresenceMonitor(CFG, 0.0)
    _, t = run(m, [(True, OWNER, 0)] * 8)
    states = []
    for i in range(120):                                     # 30 s head down, seat occupied
        m.step(Observation(t + i * 0.25, False, None, 0, occupied=True))
        states.append(m.state)
    assert State.AWAY not in states and State.STRANGER not in states


def test_covered_eyes_alternating_with_no_face_does_not_flip_between_stranger_and_away():
    # phone over the eyes: frames are unscored (score None) or the face drops out briefly
    m = PresenceMonitor(CFG, 0.0)
    _, t = run(m, [(True, OWNER, 0)] * 8)
    states = set()
    for i in range(80):
        primary = i % 6 != 0
        m.step(Observation(t + i * 0.25, primary, None, 0, occupied=False))
        states.add(m.state)
    assert states == {State.CHECKING}


def _eye_crop(skin_bgr, dx=0, dy=0, brow=8):
    import cv2
    img = np.zeros((80, 192, 3), np.uint8)
    img[:] = skin_bgr
    for cx in (52, 140):                                     # eyes sit at fixed spots in aligned crops
        cv2.ellipse(img, (cx + dx, 44 + dy), (22, 9), 0, 0, 360, (235, 235, 235), -1)
        cv2.circle(img, (cx + dx, 44 + dy), 7, (40, 30, 25), -1)
        cv2.line(img, (cx - 24 + dx, 22 + dy), (cx + 22 + dx, 18 + dy), (30, 25, 20), brow)
    return img


def test_eyes_visible_rejects_a_phone_but_not_a_different_person():
    from sentra.engine import Engine
    e = Engine.__new__(Engine)
    e.cfg, e.owner_skin, e.owner_eye, e.eyes = Config(), __import__("collections").deque(maxlen=120), None, None
    owner = _eye_crop((120, 150, 205))
    for _ in range(20):
        assert e._eyes_visible(owner)
        e._learn_eyes(owner)
    stranger = _eye_crop((70, 100, 150), dx=4, dy=-3, brow=5)          # darker skin, eyes placed a bit differently
    assert e._eyes_visible(stranger)
    phone_back = np.full((80, 192, 3), (35, 35, 40), np.uint8)
    phone_screen = np.full((80, 192, 3), (200, 160, 60), np.uint8)
    phone_screen[30:50] = (250, 250, 250)                              # bright UI band
    assert not e._eyes_visible(phone_back)
    assert not e._eyes_visible(phone_screen)
