"""Second enrolled look (glasses on / off): scoring, enrolment rules and the same-person check.
No camera or models: embeddings are made-up unit vectors."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from periocular import biohash as bh  # noqa: E402
from periocular import session as sess  # noqa: E402
from periocular.system import MAX_LOOKS, PeriocularAuth, TemplateStore  # noqa: E402
from sentra.scorer import OwnerScorer  # noqa: E402

DIM = 64
rng = np.random.default_rng(11)


def unit(v):
    return v / np.linalg.norm(v)


def turned(v, degrees, seed):
    """A unit vector `degrees` away from v (BioHash similarity is about 1 - angle / 180)."""
    o = np.random.default_rng(seed).standard_normal(DIM)
    o = unit(o - (o @ v) * v)
    a = np.radians(degrees)
    return np.cos(a) * v + np.sin(a) * o


OWNER = unit(rng.standard_normal(DIM))
GLASSES = turned(OWNER, 68, 1)            # same person, glasses on: ~0.62, below the 0.69 bar
STRANGER = turned(OWNER, 90, 2)           # unrelated person: ~0.5


def frames(v, n=8, noise=0.03, seed=0):
    r = np.random.default_rng(seed)
    return np.stack([unit(v + noise * r.standard_normal(DIM)) for _ in range(n)])


class FakeEmbedder:
    cfg = {"biohash_threshold": 0.69}


def make_auth(tmp_path):
    auth = PeriocularAuth(embedder=FakeEmbedder(), store=TemplateStore(str(tmp_path / "t.json"), protect=False))
    auth.enrol("ana", "1234", frames(OWNER))
    return auth


def test_glasses_rejected_until_a_look_is_added(tmp_path):
    auth = make_auth(tmp_path)
    assert auth.verify("ana", "1234", frames(OWNER, seed=1))["accepted"]
    assert not auth.verify("ana", "1234", frames(GLASSES, seed=2))["accepted"]
    r = auth.add_look("ana", "1234", frames(OWNER, seed=3), frames(GLASSES, seed=4))
    assert r["added"] and r["looks"] == 1 and 0.55 <= r["new_look_score"] < 0.69
    assert auth.verify("ana", "1234", frames(GLASSES, seed=5))["accepted"]
    assert not auth.verify("ana", "1234", frames(STRANGER, seed=6))["accepted"]
    # the look survives a reload and the guard's scorer uses it too
    store = TemplateStore(str(tmp_path / "t.json"), protect=False)
    sc = OwnerScorer.from_store(store, "ana", "1234", DIM, window=4, min_window=3, max_age_s=10)
    for k, e in enumerate(frames(GLASSES, n=4, seed=7)):
        sc.add(e, t=float(k), track=1)
    assert sc.score(now=3.0) >= 0.69


def test_adding_a_look_needs_the_owner_first(tmp_path):
    auth = make_auth(tmp_path)
    r = auth.add_look("ana", "1234", frames(STRANGER), frames(STRANGER, seed=1))
    assert not r["added"] and r["reason"] == "biometric mismatch"
    r = auth.add_look("ana", "0000", frames(OWNER), frames(GLASSES))                 # wrong PIN
    assert not r["added"]
    r = auth.add_look("ana", "1234", frames(OWNER), frames(GLASSES), live=False)     # no blinks
    assert not r["added"] and r["reason"] == "liveness failed"
    assert "looks" not in auth.store.db["ana"] or not auth.store.db["ana"]["looks"]


def test_a_stranger_swapped_in_after_the_check_is_refused(tmp_path):
    auth = make_auth(tmp_path)
    r = auth.add_look("ana", "1234", frames(OWNER), frames(STRANGER, seed=1))
    assert not r["added"] and r["new_look_score"] < 0.55
    assert not auth.verify("ana", "1234", frames(STRANGER, seed=2))["accepted"]


def test_number_of_looks_is_capped(tmp_path):
    auth = make_auth(tmp_path)
    for k in range(MAX_LOOKS):
        assert auth.add_look("ana", "1234", frames(OWNER, seed=k), frames(turned(OWNER, 60, 100 + k)))["added"]
    r = auth.add_look("ana", "1234", frames(OWNER, seed=9), frames(GLASSES))
    assert not r["added"] and "already" in r["reason"]


def test_revoking_removes_every_look(tmp_path):
    auth = make_auth(tmp_path)
    auth.add_look("ana", "1234", frames(OWNER), frames(GLASSES))
    assert auth.revoke("ana", "1234", frames(GLASSES, seed=3))["revoked"]
    assert "ana" not in auth.store.db


def test_same_person_check_between_the_two_steps():
    s = sess.Session.__new__(sess.Session)
    s.anchor = (np.array([320.0, 240.0]), 100.0, 10.0)
    eyes = lambda cx, iod: (np.array([cx - iod / 2, 240.0]), np.array([cx + iod / 2, 240.0]))  # noqa: E731
    assert s._same_person(*eyes(330, 100), 100.0, 10.5)                 # small move: fine
    assert not s._same_person(*eyes(500, 100), 100.0, 11.0)             # jumped across the frame
    s.anchor = (np.array([330.0, 240.0]), 100.0, 11.0)
    assert not s._same_person(*eyes(330, 150), 150.0, 11.2)             # suddenly much closer: someone else
    s.anchor = (np.array([330.0, 240.0]), 100.0, 11.0)
    assert not s._same_person(*eyes(330, 100), 100.0, 11.0 + sess.MAX_GAP_S + 0.1)   # gone too long
    assert bh.N_BITS == 1024


def test_wrong_pin_is_caught_before_the_camera(tmp_path):
    from periocular.system import pin_tag
    auth = make_auth(tmp_path)
    assert auth.check_pin("ana", "1234")["ok"]
    r = auth.check_pin("ana", "4321")
    assert not r["ok"] and r["reason"] == "wrong PIN"
    assert auth.store.attempts["ana"]["fails"] == 1                    # counts toward the throttle
    v = auth.verify("ana", "4321", frames(OWNER))
    assert not v["accepted"] and v["reason"] == "wrong PIN"
    s = sess.Session(auth)
    assert "Wrong PIN" in s.start("verify", "ana", "4321")
    # the tag is short: different PINs share it (1 in 4096), so it can't confirm a PIN offline
    salt = bytes.fromhex(auth.store.db["ana"]["salt"])
    tags = [pin_tag(f"{k:06d}", salt) for k in range(300)]
    assert len(set(tags)) < len(tags) and len(auth.store.db["ana"]["pin_tag"]) == 3


def test_older_profiles_get_a_pin_tag_on_the_next_good_check(tmp_path):
    auth = make_auth(tmp_path)
    del auth.store.db["ana"]["pin_tag"]
    assert auth.check_pin("ana", "9999")["reason"] == "unchecked"       # can't tell yet
    assert auth.verify("ana", "1234", frames(OWNER, seed=1))["accepted"]
    assert "pin_tag" in auth.store.db["ana"] and not auth.check_pin("ana", "9999")["ok"]
