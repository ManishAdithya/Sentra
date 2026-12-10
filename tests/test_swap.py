"""Someone slides into the owner's seat without the face leaving the frame (same face track, no
dot), and their eye region still clears owner_threshold on the template, as a close relative's
can (~0.70-0.72). The swap check compares the eyes with how the confirmed owner looked earlier
in the session, and then asks for a clearly stronger match."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from sentra.config import Config  # noqa: E402
from sentra.monitor import Observation, PresenceMonitor, State  # noqa: E402
from sentra.scorer import OwnerScorer  # noqa: E402

CFG = Config(fps=4, owner_threshold=0.69, stranger_threshold=0.66, away_s=10, stranger_s=3, unverified_s=60,
             new_face_verify_s=20, liveness_checks=False, gaze_check=True)


def run(m, frames, t0=0.0, dt=0.25):
    out, t = [], t0
    for score, familiar in frames:
        out += [(t, a) for a in m.step(Observation(t, True, score, familiar=familiar))]
        t += dt
    return out, t


def test_relative_after_a_swap_is_locked():
    m = PresenceMonitor(CFG, 0.0)
    _, t = run(m, [(0.90, True)] * 80)                       # the owner, 20 s
    assert m.state == State.OWNER
    acts, t = run(m, [(0.71, False)] * 200, t0=t)           # mom: 0.71 clears 0.69 but isn't familiar
    kinds = [(a.kind, a.reason) for _, a in acts]
    assert kinds[0] == ("swap", "eye region changed")
    assert kinds[-1][0] == "lock"
    lock_t = next(at for at, a in acts if a.kind == "lock")
    assert lock_t - 20.0 <= CFG.new_face_verify_s + 0.5     # within the new-face window, not 60 s


def test_without_the_swap_check_the_relative_passes():
    m = PresenceMonitor(CFG, 0.0)
    _, t = run(m, [(0.90, None)] * 80)
    acts, _ = run(m, [(0.71, None)] * 400, t0=t)            # what happened before: never locked
    assert acts == [] and m.state == State.OWNER


def test_owner_with_a_strong_match_clears_the_suspicion():
    m = PresenceMonitor(CFG, 0.0)
    _, t = run(m, [(0.90, True)] * 80)
    # glasses on: eyes changed, template still sure. The engine starts its reference again from the
    # confirmed window, so the next frames are no longer "unfamiliar".
    acts, t = run(m, [(0.88, False)] + [(0.88, None)] * 7, t0=t)
    assert [a.kind for _, a in acts] == ["swap"]
    assert m.state == State.OWNER and not m.suspect
    acts, _ = run(m, [(0.90, True)] * 400, t0=t)
    assert acts == []


def test_familiar_eyes_clear_the_suspicion():
    m = PresenceMonitor(CFG, 0.0)
    _, t = run(m, [(0.90, True)] * 80)
    _, t = run(m, [(0.72, False)] * 4, t0=t)
    assert m.suspect and m.state == State.CHECKING
    run(m, [(0.72, True)] * 4, t0=t)                         # the owner was back all along (noise)
    assert m.state == State.OWNER and not m.suspect


# ------------------------------------------------------------------ engine side
def engine_with(scorer, monitor):
    from sentra.engine import Engine
    e = Engine.__new__(Engine)
    e.cfg, e.scorer, e.monitor = CFG, scorer, monitor
    e.owner_ref, e.win_mean, e.ref_sim, e.unfamiliar, e.last_emb_t = None, None, None, 0, None
    return e


def unit(v):
    return v / np.linalg.norm(v)


def test_engine_flags_a_different_person_on_the_same_track():
    rng = np.random.default_rng(0)
    dim = 32
    owner, mom = unit(rng.normal(size=dim)), unit(rng.normal(size=dim))
    mom = unit(0.6 * owner + 0.8 * unit(mom - (mom @ owner) * owner))    # cosine 0.6 to the owner
    sc = OwnerScorer("00" * 128, 1024, 1, dim, window=6, min_window=3, max_age_s=3.0)
    m = PresenceMonitor(CFG, 0.0)
    m.state = State.OWNER
    e = engine_with(sc, m)
    t, seen = 0.0, []
    for k in range(60):                                       # owner, then mom on the same track
        person = owner if k < 30 else mom
        sc.add(unit(person + rng.normal(0, 0.05, dim)), t, track=1)
        seen.append(e._familiar(t))
        e._update_owner_ref(False)
        t += 0.25
    assert e.owner_ref is not None and float(e.owner_ref @ owner) > 0.95
    assert False not in seen[:30]
    first = seen.index(False)
    assert 30 < first <= 39                                  # within ~2 s of the swap (a full window, then 4 frames)
    assert float(e.owner_ref @ owner) > 0.95                 # mom never got into the reference


def test_engine_does_not_flag_the_same_person_with_noise():
    rng = np.random.default_rng(1)
    dim = 32
    owner = unit(rng.normal(size=dim))
    sc = OwnerScorer("00" * 128, 1024, 1, dim, window=6, min_window=3, max_age_s=3.0)
    m = PresenceMonitor(CFG, 0.0)
    m.state = State.OWNER
    e = engine_with(sc, m)
    t = 0.0
    for k in range(400):
        drift = unit(owner + 0.002 * k * unit(np.arange(dim) - dim / 2))  # slow light change
        sc.add(unit(drift + rng.normal(0, 0.08, dim)), t, track=1)
        assert e._familiar(t) is not False
        e._update_owner_ref(False)
        t += 0.25


# ------------------------------------------------------------------ rubbing the eyes, a sneeze
def test_face_hidden_for_two_seconds_keeps_its_track():
    from sentra.tracking import FaceTracker
    from test_hardening import face
    tr = FaceTracker(coast_s=5.0)
    owner = tr.update([face(300, 200, 80)], [(0, 0)], 0.0).id
    for i in range(1, 9):
        assert tr.update([], [], 0.25 * i) is None            # hands over the face, 2 s
    p = tr.update([face(420, 260, 80)], [(0, 0)], 2.25)       # back, head moved by the sneeze
    assert p.id == owner and not tr.changed


def test_back_after_a_sneeze_no_dot_but_must_be_confirmed_again():
    m = PresenceMonitor(CFG, 0.0)
    out, t = [], 0.0
    for _ in range(80):                                       # the owner, 20 s
        out += m.step(Observation(t, True, 0.90, familiar=True)); t += 0.25
    for _ in range(8):                                        # face hidden 2 s, seat looks empty
        out += m.step(Observation(t, False)); t += 0.25
    lock_t = None
    for _ in range(4 * 40):                                   # back, head turned: never scored
        acts = m.step(Observation(t, True, None))
        out += acts
        if any(a.kind == "lock" for a in acts):
            lock_t = t
            break
        t += 0.25
    assert not [a for a in out if a.kind == "gaze_challenge"]
    assert lock_t is not None and lock_t - 22.0 <= CFG.new_face_verify_s + 0.5
