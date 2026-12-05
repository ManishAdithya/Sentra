"""Tests for the hardening work: fresh evidence, camera health, frozen frames, face tracking,
lock confirmation, liveness, onlookers, wake from sleep, storage, config and PIN policy.

Everything runs without a camera, models or Windows: the camera, landmarker, embedder, clock
and Windows lock calls are replaced by small fakes.

    python -m pytest tests -q
"""
import json
import os
import sys
import threading
import time

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from periocular import biohash as bh
from periocular import securefile
from periocular.detect import IRIS_CENTERS, L_EYE, R_EYE, gaze
from periocular.system import TemplateStore
from sentra import camera as camlib
from sentra import quality, winapi
from sentra.config import Config
from sentra.monitor import Observation, PresenceMonitor, State
from sentra.scorer import OwnerScorer
from sentra.security import pin_problem
from sentra.tracking import FaceTracker

DIM = 32
RNG = np.random.default_rng(7)
OWNER_VEC = RNG.standard_normal(DIM)
OWNER_VEC /= np.linalg.norm(OWNER_VEC)
STRANGER_VEC = RNG.standard_normal(DIM)
STRANGER_VEC /= np.linalg.norm(STRANGER_VEC)
SEED = 4242


def cfg(**kw):
    base = dict(fps=4, owner_threshold=0.69, stranger_threshold=0.62, away_s=10, stranger_s=3, unverified_s=45,
                onlooker_s=1.5, onlooker_clear_s=1.0, liveness_checks=False, camera_fault_lock_s=20,
                liveness_window_s=60, challenge_s=8, resume_verify_s=20)
    base.update(kw)
    return Config(**base)


# =========================================================== scorer: fresh evidence only
def make_scorer(**kw):
    tmpl = bh.to_hex(bh.biohash(OWNER_VEC, SEED))
    return OwnerScorer(tmpl, bh.N_BITS, SEED, DIM, **kw)


def test_scorer_never_scores_from_stale_embeddings():
    s = make_scorer(window=6, min_window=3, max_age_s=3.0)
    for i in range(3):
        s.add(OWNER_VEC, t=i * 0.25, track=1)
    assert s.score(now=0.6) > 0.9
    # the owner looks away; 4 s later nothing old may count
    assert s.score(now=4.0) is None
    s.add(OWNER_VEC, t=4.0, track=1)
    assert s.score(now=4.0) is None            # one fresh embedding is not enough evidence


def test_scorer_never_mixes_two_tracks():
    s = make_scorer(window=6, min_window=3, max_age_s=3.0)
    for i in range(5):
        s.add(OWNER_VEC, t=i * 0.25, track=1)
    s.add(STRANGER_VEC, t=1.5, track=2)       # someone else: the owner's window must not carry over
    assert s.fresh_count(1.5) == 1
    assert s.score(1.5) is None


def test_scorer_clone_keeps_key_but_not_evidence():
    s = make_scorer()
    for i in range(3):
        s.add(OWNER_VEC, t=0.0, track=1)
    c = s.clone()
    assert c.score(0.0) is None
    for i in range(3):
        c.add(OWNER_VEC, t=0.0, track=1)
    assert c.score(0.0) > 0.9


# =========================================================== monitor: new states and invariants
def step_all(m, obs):
    out = []
    for ob in obs:
        out += [(ob.t, a) for a in m.step(ob)]
    return out


def test_identity_change_drops_owner_immediately():
    m = PresenceMonitor(cfg(), 0.0)
    m.step(Observation(0.0, True, 0.8))
    assert m.state == State.OWNER
    m.step(Observation(0.25, True, None, identity_changed=True))
    assert m.state == State.CHECKING


def test_unscored_frames_never_refresh_the_owner():
    """Present but never scoreable (poor light, turned away): bounded by unverified_s."""
    c = cfg()
    m = PresenceMonitor(c, 0.0)
    m.step(Observation(0.0, True, 0.8))
    obs = [Observation(0.25 * i, True, None, quality="dark") for i in range(1, 400)]
    acts = step_all(m, obs)
    assert [a.kind for _, a in acts] == ["lock"]
    assert abs(acts[0][0] - c.unverified_s) < 0.3


def test_camera_fault_locks_after_timeout_and_is_reported():
    c = cfg(camera_fault_lock_s=20)
    m = PresenceMonitor(c, 0.0)
    m.step(Observation(0.0, True, 0.8))
    acts = step_all(m, [Observation(1 + 0.25 * i, False, camera="no_frames") for i in range(120)])
    assert m.state == State.LOCKING and [(a.kind, a.reason) for _, a in acts] == [("lock", "camera")]
    assert abs(acts[0][0] - 21.0) < 0.3


def test_camera_fault_keeps_shield_up():
    m = PresenceMonitor(cfg(), 0.0)
    step_all(m, [Observation(0.25 * i, True, 0.8, onlookers=1) for i in range(12)])
    assert m.shield
    m.step(Observation(3.5, False, camera="frozen"))
    assert m.shield and m.state == State.CAMERA


def test_liveness_challenge_after_no_blinks_and_pass():
    c = cfg(liveness_checks=True, liveness_window_s=60, challenge_s=8)
    m = PresenceMonitor(c, 0.0)
    acts = step_all(m, [Observation(0.25 * i, True, 0.8) for i in range(250)])     # 62 s, no blink
    assert ("challenge", "no blink seen") in [(a.kind, a.reason) for _, a in acts]
    assert m.state == State.CHALLENGE and m.in_challenge
    # during the challenge an owner score can't refresh the owner
    before = m.last_owner
    m.step(Observation(63.0, True, 0.85))
    assert m.last_owner == before
    m.challenge_passed(64.0)
    m.step(Observation(64.25, True, 0.85))
    assert m.state == State.OWNER and not m.in_challenge


def test_liveness_challenge_failure_locks():
    c = cfg(liveness_checks=True, liveness_window_s=60, challenge_s=8)
    m = PresenceMonitor(c, 0.0)
    acts = step_all(m, [Observation(0.25 * i, True, 0.8) for i in range(320)])     # 80 s, never blinks
    assert [(a.kind, a.reason) for _, a in acts] == [("challenge", "no blink seen"), ("lock", "liveness")]


def test_natural_blinks_avoid_any_challenge():
    c = cfg(liveness_checks=True, liveness_window_s=60)
    m = PresenceMonitor(c, 0.0)
    obs = [Observation(0.25 * i, True, 0.8, blink=(i % 20 == 0)) for i in range(1200)]   # 5 min, blinks every 5 s
    assert step_all(m, obs) == []


def test_new_face_must_blink_soon():
    c = cfg(liveness_checks=True, liveness_window_s=90)
    m = PresenceMonitor(c, 0.0)
    m.step(Observation(0.0, True, 0.8, blink=True))
    m.step(Observation(5.0, True, None, identity_changed=True))
    acts = step_all(m, [Observation(5.25 + 0.25 * i, True, 0.8) for i in range(200)])
    t_chal = [t for t, a in acts if a.kind == "challenge"]
    assert t_chal and t_chal[0] <= 5.0 + 30.5         # not a full 90 s window for a new face


def test_resume_after_wake_has_a_short_grace():
    c = cfg(unverified_s=45, resume_verify_s=20)
    m = PresenceMonitor(c, 0.0)
    m.resume(100.0, c.resume_verify_s)
    acts = step_all(m, [Observation(100 + 0.25 * i, True, None) for i in range(200)])
    assert [(a.kind, a.reason) for _, a in acts] == [("lock", "unverified")]
    assert abs(acts[0][0] - 120.0) < 0.3


def test_long_eye_closure_is_reported_as_asleep():
    m = PresenceMonitor(cfg(unverified_s=45), 0.0)
    m.step(Observation(0.0, True, 0.8))
    obs = [Observation(0.25 * i, True, None, eyes_closed_s=max(0.0, 0.25 * i - 5)) for i in range(1, 200)]
    acts = step_all(m, obs)
    assert [(a.kind, a.reason) for _, a in acts] == [("lock", "asleep")]


def test_lock_states_are_inert_and_resume_resets():
    m = PresenceMonitor(cfg(), 0.0)
    m.step(Observation(0.0, True, 0.4))
    acts = step_all(m, [Observation(0.25 * i, True, 0.4) for i in range(1, 20)])
    assert m.state == State.LOCKING
    assert step_all(m, [Observation(10 + i, True, 0.4) for i in range(5)]) == []
    m.mark_lock_failed()
    assert not m.active
    m.resume(20.0)
    assert m.state == State.CHECKING and m.stranger_since is None and m.lock_reason == ""


# =========================================================== frozen frames and camera health
def test_frozen_detector_flags_identical_frames_only():
    rng = np.random.default_rng(1)
    base = rng.integers(0, 255, (240, 320, 3), np.uint8)
    fd = camlib.FrozenDetector(frozen_s=6.0)
    assert not any(fd.update(base, 0.25 * i) for i in range(20))       # 5 s identical: not yet
    assert fd.update(base, 6.5)                                        # > 6 s identical: frozen
    # a still person in a still room: same scene plus sensor noise -> never frozen
    fd = camlib.FrozenDetector(frozen_s=6.0)
    for i in range(60):
        noisy = np.clip(base.astype(np.int16) + rng.normal(0, 2.0, base.shape), 0, 255).astype(np.uint8)
        assert not fd.update(noisy, 0.25 * i)


class _Cap:
    def __init__(self, opened=True, frames=None, hang=None):
        self.opened, self.frames, self.hang, self.released = opened, frames, hang, False

    def isOpened(self):
        return self.opened

    def read(self):
        if self.hang is not None:
            self.hang.wait()
            return False, None
        time.sleep(0.01)
        return True, np.zeros((48, 64, 3), np.uint8)

    def release(self):
        self.released = True


def test_camera_open_failure_is_reported():
    src = camlib.CameraSource(0, opener=lambda i: _Cap(opened=False), max_open_attempts=2)
    src.start()
    src._thread.join(timeout=5)
    assert src.health(time.monotonic(), 2.0) == camlib.OPEN_FAILED


def test_hung_camera_read_cannot_block_and_is_detected():
    hang = threading.Event()
    src = camlib.CameraSource(0, opener=lambda i: _Cap(hang=hang))
    src.start()
    time.sleep(0.2)
    now = time.monotonic()
    assert src.health(now, 1.5) == camlib.STARTING
    assert src.health(now + 5.0, 1.5) == camlib.NO_FRAMES             # no frame for longer than allowed
    t = time.monotonic()
    src.stop(wait=0.3)                                                 # returns although read() hangs
    assert time.monotonic() - t < 1.0
    hang.set()


def test_camera_delivers_fresh_frames():
    src = camlib.CameraSource(0, opener=lambda i: _Cap())
    src.start()
    time.sleep(0.2)
    f, t, seq = src.latest()
    assert f is not None and seq > 0 and src.health(time.monotonic(), 1.0) == camlib.OK
    src.stop()
    assert src.latest()[0] is None


def test_list_cameras_uses_only_working_devices():
    caps = {0: _Cap(), 1: _Cap(opened=False), 2: _Cap()}
    assert camlib.list_cameras(3, opener=lambda i: caps[i]) == [0, 2]


# =========================================================== lock confirmation
def test_lock_request_confirms_only_when_windows_reports_locked():
    state = {"locked": False, "calls": 0}

    def lock():
        state["calls"] += 1
        return True

    req = winapi.LockRequest(0.0, confirm_s=3.0, retries=3, lock=lock, locked=lambda: state["locked"])
    req.attempt(0.0)
    assert req.poll(1.0) == "pending"
    state["locked"] = True
    assert req.poll(1.5) == "confirmed" and state["calls"] == 1


def test_lock_request_retries_then_fails():
    calls = []
    req = winapi.LockRequest(0.0, confirm_s=2.0, retries=3, lock=lambda: calls.append(1) or True,
                             locked=lambda: False)
    req.attempt(0.0)
    results = [req.poll(t * 0.5) for t in range(1, 20)]
    assert results[-1] == "failed" and len(calls) == 3


def test_lock_request_dry_run_is_simulated():
    req = winapi.LockRequest(0.0, dry_run=True, lock=lambda: pytest.fail("must not lock in dry run"),
                             locked=lambda: False)
    assert req.attempt(0.0) == "confirmed" and req.poll(0.1) == "confirmed"


# =========================================================== tracking
def face(cx, cy, iod=60.0, ear=0.3, look=(0.0, 0.0)):
    """Synthetic 478-point face: points spread over a face box, eyes placed for a given EAR,
    irises centred in the eyes and shifted by `look` (eye widths) for a sideways glance."""
    pts = np.zeros((478, 2), np.float32)
    g = np.linspace(-1, 1, 22)
    gx, gy = np.meshgrid(g, g)
    grid = np.stack([gx.ravel(), gy.ravel()], 1)[:478]
    pts[:] = np.array([cx, cy + 0.3 * iod]) + grid * np.array([1.0 * iod, 1.3 * iod])
    for idx, ex in ((R_EYE, cx - iod / 2), (L_EYE, cx + iod / 2)):
        w = 0.3 * iod
        h = ear * w
        pts[idx[0]] = (ex - w / 2, cy)
        pts[idx[3]] = (ex + w / 2, cy)
        pts[idx[1]] = (ex - w / 6, cy - h / 2)
        pts[idx[2]] = (ex + w / 6, cy - h / 2)
        pts[idx[4]] = (ex + w / 6, cy + h / 2)
        pts[idx[5]] = (ex - w / 6, cy + h / 2)
    for i, ex in zip(IRIS_CENTERS, (cx - iod / 2, cx + iod / 2)):
        pts[i] = (ex + look[0] * 0.3 * iod, cy + look[1] * 0.3 * iod)
    return pts


def test_tracker_keeps_owner_while_moving():
    tr = FaceTracker()
    ids = set()
    for i in range(40):
        p = tr.update([face(300 + 4 * i, 200 + 2 * i)], [(0.0, 0.0)], 0.25 * i)
        ids.add(p.id)
    assert len(ids) == 1


def test_tracker_brief_closer_face_does_not_take_over_but_persistent_one_does():
    tr = FaceTracker(switch_s=1.0)
    owner = tr.update([face(300, 200, 60)], [(0, 0)], 0.0).id
    p = tr.update([face(300, 200, 60), face(520, 220, 90)], [(0, 0), (0, 0)], 0.25)
    assert p.id == owner and not tr.changed
    t = 0.25
    switched = False
    for _ in range(8):
        t += 0.25
        p = tr.update([face(300, 200, 60), face(520, 220, 90)], [(0, 0), (0, 0)], t)
        switched |= tr.changed
    assert p.id != owner and switched


def test_tracker_new_person_in_the_seat_is_a_new_identity():
    tr = FaceTracker(coast_s=1.0)
    owner = tr.update([face(300, 200)], [(0, 0)], 0.0).id
    for i in range(1, 6):
        tr.update([], [], 0.25 * i)                       # owner leaves; coast expires after 1 s
    p = tr.update([face(305, 205)], [(0, 0)], 2.0)        # someone sits in the same spot
    assert p.id != owner and tr.changed


def test_onlooker_needs_attention_not_just_presence():
    def run(other_pose, step_px, n=12):
        tr = FaceTracker()
        cnt = 0
        for i in range(n):
            t = 0.25 * i
            tr.update([face(300, 220, 80), face(560 - step_px * i, 160, 40)], [(0, 0), other_pose], t)
            cnt = tr.onlookers(t, 0.25, 25.0, 1)
        return cnt

    assert run((0, 5), 0) == 1          # facing the screen, standing still behind you
    assert run((0, 70), 0) == 0         # sitting nearby, facing elsewhere
    assert run((0, 5), 30) == 0         # walking past quickly


def test_tiny_background_faces_are_not_onlookers():
    tr = FaceTracker()
    for i in range(12):
        tr.update([face(300, 220, 80), face(560, 120, 18)], [(0, 0), (0, 0)], 0.25 * i)
        n = tr.onlookers(0.25 * i, 0.25, 25.0, 2)
    assert n == 0


# =========================================================== image quality
def _crop(mean, noise=30.0, seed=0, blur=False):
    import cv2
    rng = np.random.default_rng(seed)
    g = np.clip(rng.normal(mean, noise, (80, 192)), 0, 255).astype(np.uint8)
    cv2.ellipse(g, (52, 44), (22, 9), 0, 0, 360, int(min(255, mean + 60)), -1)
    cv2.ellipse(g, (140, 44), (22, 9), 0, 0, 360, int(min(255, mean + 60)), -1)
    if blur:
        g = cv2.GaussianBlur(g, (0, 0), 6)
    return g


def test_quality_gate():
    assert quality.assess(_crop(120), 70).ok
    assert quality.assess(_crop(20, noise=5), 70).reason == "dark"
    assert quality.assess(_crop(240, noise=5), 70).reason == "bright"
    assert quality.assess(_crop(120, noise=30, blur=True), 70).reason in ("blur", "flat")
    assert quality.assess(_crop(120), 30, min_iod_px=45).reason == "small"


# =========================================================== config
def test_config_validation_clamps_and_fixes_types(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"fps": 0, "away_s": "ten", "owner_threshold": 2.0, "stranger_threshold": 0.9,
                             "shield_enabled": "yes", "unknown": 1, "window": 4, "min_window": 9}))
    c = Config.load(str(p))
    assert c.fps == 1.0 and c.away_s == Config().away_s and c.owner_threshold == 0.95
    assert c.stranger_threshold <= c.owner_threshold and c.shield_enabled is True
    assert c.min_window <= c.window


def test_corrupt_config_is_set_aside(tmp_path):
    p = tmp_path / "c.json"
    p.write_text("{not json")
    c = Config.load(str(p))
    assert c == Config() and not p.exists()
    assert any(f.name.startswith("c.json.corrupt-") for f in tmp_path.iterdir())


def test_config_save_is_atomic_and_minimal(tmp_path):
    p = tmp_path / "c.json"
    c = Config()
    c.away_s = 30.0
    c.save(str(p))
    assert json.loads(p.read_text()) == {"away_s": 30.0}
    assert not (tmp_path / "c.json.tmp").exists()


# =========================================================== template store
LEGACY = {"users": {"ana": {"salt": "00" * 16, "template": "ab" * 128, "bits": 1024, "version": 1,
                            "enrolled": "2026-01-01 10:00:00"}}, "versions": {"ana": 1}}


def test_legacy_store_is_migrated_without_losing_profiles(tmp_path):
    p = tmp_path / "templates.json"
    p.write_text(json.dumps(LEGACY))
    s = TemplateStore(str(p), protect=False)
    assert s.db["ana"]["template"] == "ab" * 128
    doc = json.loads(p.read_text())
    assert doc["format"] == securefile.FORMAT                    # migrated in place
    s2 = TemplateStore(str(p), protect=False)
    assert s2.db == s.db and s2.recovered_from is None


@pytest.mark.skipif(not securefile.IS_WINDOWS, reason="DPAPI is Windows-only")
def test_dpapi_store_round_trip_and_hides_content(tmp_path):
    p = tmp_path / "templates.json"
    p.write_text(json.dumps(LEGACY))
    TemplateStore(str(p), protect=True)
    raw = p.read_text()
    assert "ab" * 128 not in raw and "ana" not in raw            # nothing readable on disk
    assert TemplateStore(str(p), protect=True).db["ana"]["version"] == 1


def test_damaged_store_is_quarantined_not_overwritten(tmp_path):
    p = tmp_path / "templates.json"
    TemplateStore(str(p), protect=False)
    s = TemplateStore(str(p), protect=False)
    s.db = dict(LEGACY["users"])
    s.save()
    doc = json.loads(p.read_text())
    doc["data"] = doc["data"][:-8] + "AAAAAAA="                  # flip some bytes
    p.write_text(json.dumps(doc))
    s2 = TemplateStore(str(p), protect=False)
    assert s2.db == {} and s2.recovered_from and os.path.exists(s2.recovered_from)
    log = (tmp_path / "audit_log.jsonl").read_text()
    assert "store_corrupt" in log


def test_attempt_throttling_backs_off_and_resets():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        s = TemplateStore(os.path.join(d, "t.json"), protect=False)
        waits = [s.record_attempt("ana", False, now=1000.0) for _ in range(7)]
        assert waits[:4] == [0, 0, 0, 0] and waits[4] == 30 and waits[5] == 60 and waits[6] == 120
        assert s.wait_s("ana", now=1000.0) == 120 and s.wait_s("ana", now=1200.0) == 0
        s2 = TemplateStore(os.path.join(d, "t.json"), protect=False)   # survives a restart
        assert s2.wait_s("ana", now=1000.0) == 120
        s2.record_attempt("ana", True)
        assert s2.wait_s("ana", now=1000.0) == 0


# =========================================================== PIN policy
def test_pin_policy_for_new_profiles():
    assert pin_problem("1234")
    assert pin_problem("111111")
    assert pin_problem("123456") and pin_problem("987654")
    assert pin_problem("ana123", "ana123")
    assert pin_problem("482913") == ""
    assert pin_problem("blue-tiger") == ""


# =========================================================== engine integration (fakes)
class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FakeCam:
    def __init__(self, clock):
        self.clock, self.frame, self.t, self.seq = clock, None, None, 0
        self.status = camlib.OK
        self.started = self.stopped = 0

    def push(self, frame):
        self.frame, self.t, self.seq = frame, self.clock(), self.seq + 1

    def start(self):
        self.started += 1

    def stop(self, wait=2.0):
        self.stopped += 1

    def latest(self):
        return self.frame, self.t, self.seq

    def health(self, now, timeout):
        return self.status


class FakeLM:
    def __init__(self):
        self.faces, self.last_poses = [], []
        self.pose = (0.0, 0.0)
        self.fail = False

    def detect_all(self, frame, ts):
        if self.fail:
            raise RuntimeError("inference failed")
        self.last_poses = [self.pose] * len(self.faces)
        return list(self.faces)

    def close(self):
        pass


class FakeStore:
    path = os.path.join(os.path.dirname(__file__), "_unused", "templates.json")

    def __init__(self):
        self.events = []

    def log(self, **e):
        self.events.append(e)


class FakeAuth:
    def __init__(self):
        self.store = FakeStore()
        self.who = "owner"

    def emb(self, crops):
        v = OWNER_VEC if self.who == "owner" else STRANGER_VEC
        return np.array([v + 0.02 * RNG.standard_normal(DIM)])


def _scene():
    import cv2
    rng = np.random.default_rng(123)
    img = np.empty((480, 640, 3), np.float32)
    img[:] = (120, 150, 205)                                      # skin-toned scene with fixed texture
    tex = cv2.GaussianBlur(rng.normal(0, 60, (480, 640)).astype(np.float32), (0, 0), 1.5)
    return img + tex[..., None]


SCENE = _scene()


def frame(seed):
    """The same scene every time plus a little sensor noise, like a real still webcam picture."""
    rng = np.random.default_rng(seed)
    return np.clip(SCENE + rng.normal(0, 2.5, SCENE.shape), 0, 255).astype(np.uint8)


@pytest.fixture
def rig(monkeypatch):
    locked = {"v": False, "calls": 0}

    def lock():
        locked["calls"] += 1
        locked["v"] = locked.get("works", True)
        return True

    monkeypatch.setattr(winapi, "is_locked", lambda: locked["v"])
    monkeypatch.setattr(winapi, "lock_workstation", lock)
    from sentra.engine import Engine
    clock = FakeClock()
    cam, lm, auth, events = FakeCam(clock), FakeLM(), FakeAuth(), []
    c = cfg(liveness_checks=False)
    eng = Engine(c, auth, make_scorer(window=6, min_window=3, max_age_s=3.0), "ana",
                 lambda k, p: events.append((k, p)), clock=clock, camera=cam, landmarker=lm)

    class Rig:
        pass

    r = Rig()
    r.eng, r.clock, r.cam, r.lm, r.auth, r.events, r.locked = eng, clock, cam, lm, auth, events, locked
    r.n = 0

    def tick(faces=None, new_frame=True, dt=0.25, frm=None):
        r.clock.t += dt
        if faces is not None:
            lm.faces = faces
        if new_frame:
            r.n += 1
            cam.push(frame(r.n) if frm is None else frm)
        eng._iterate(r.clock.t, 0.25)
        return eng.monitor.state

    r.tick = tick
    return r


def test_engine_confirms_owner_then_locks_a_stranger_with_confirmation(rig):
    for _ in range(6):
        st = rig.tick([face(320, 200, 80)])
    assert st == State.OWNER
    rig.auth.who = "stranger"
    states = [rig.tick([face(320, 200, 80)]) for _ in range(30)]
    assert State.STRANGER in states
    assert rig.locked["calls"] == 1 and rig.eng.monitor.state == State.LOCKED
    ev = [e for e in rig.auth.store.events if e["event"] == "sentra_lock"]
    assert ev and ev[0]["reason"] == "stranger" and ev[0]["confirmed"] is True


def test_engine_never_reuses_a_frame(rig):
    for _ in range(6):
        rig.tick([face(320, 200, 80)])
    seen = rig.eng.scorer.fresh_count(rig.clock.t)
    calls = []
    orig = rig.eng._observe
    rig.eng._observe = lambda f, t: calls.append(t) or orig(f, t)
    for _ in range(16):
        rig.tick(new_frame=False)                           # camera delivers nothing new for 4 s
    assert calls == []                                      # the old frame is never analysed again
    assert rig.eng.scorer.fresh_count(rig.clock.t) == 0 <= seen
    assert rig.eng.scorer.score(rig.clock.t) is None        # and its evidence has expired


def test_engine_camera_loss_goes_to_camera_state_and_locks(rig):
    for _ in range(6):
        rig.tick([face(320, 200, 80)])
    rig.cam.status = camlib.NO_FRAMES
    states = [rig.tick(new_frame=False) for _ in range(100)]
    assert State.CAMERA in states
    assert rig.locked["calls"] == 1
    assert any(e["event"] == "camera_restart" for e in rig.auth.store.events)
    restarts = [e for e in rig.auth.store.events if e["event"] == "camera_restart"]
    assert len(restarts) <= 3                               # bounded recovery


def test_engine_frozen_camera_is_a_camera_fault(rig):
    still = frame(99)
    seen = []
    for _ in range(40):
        rig.tick([face(320, 200, 80)], frm=still)
        seen.append((rig.eng.monitor.state, rig.eng.health["camera"]))
    assert (State.CAMERA, camlib.FROZEN) in seen
    assert seen[0][0] != State.CAMERA                       # a few identical frames alone are not "frozen"


def test_engine_reports_lock_failure_and_owner_uncovers(rig):
    rig.locked["works"] = False
    for _ in range(6):
        rig.tick([face(320, 200, 80)])
    rig.eng.lock_now()
    for _ in range(60):
        rig.tick([face(320, 200, 80)])
        if rig.eng.monitor.state == State.LOCK_FAILED:
            break
    assert rig.eng.monitor.state == State.LOCK_FAILED
    assert any(k == "lock_failed" for k, _ in rig.events)
    assert not any(e["event"] == "sentra_lock" for e in rig.auth.store.events)   # never logged as locked
    for _ in range(8):
        rig.tick([face(320, 200, 80)])
    assert rig.eng.monitor.state in (State.OWNER, State.CHECKING)
    assert any(k == "cover_off" for k, _ in rig.events)


def test_engine_new_person_in_front_resets_evidence(rig):
    for _ in range(6):
        rig.tick([face(320, 200, 80)])
    assert rig.eng.monitor.state == State.OWNER
    rig.auth.who = "stranger"
    rig.tick([])                                            # owner leaves
    for _ in range(5):
        rig.tick([])
    st = rig.tick([face(330, 205, 80)])                     # someone else sits down
    assert st != State.OWNER
    assert rig.eng.scorer.fresh_count(rig.clock.t) <= 1


def test_engine_wake_from_sleep_discards_evidence(rig):
    for _ in range(6):
        rig.tick([face(320, 200, 80)])
    rig.eng._on_wake(rig.clock.t + 3600, 3600)
    assert rig.eng.scorer.fresh_count(rig.clock.t) == 0
    assert rig.eng.monitor.state == State.CHECKING
    assert any(e["event"] == "wake" for e in rig.auth.store.events)


def test_engine_thread_failure_is_visible(rig):
    rig.lm.fail = True
    rig.lm.faces = [face(320, 200, 80)]
    rig.cam.push(frame(1))
    orig = rig.eng._iterate

    def iterate(tick, period):
        rig.cam.push(frame(int(tick * 1000)))
        return orig(tick, period)

    rig.eng._iterate = iterate
    rig.eng.start()
    rig.eng.thread.join(timeout=10)
    assert not rig.eng.thread.is_alive() and rig.eng.error and not rig.eng.alive
    assert any(k == "fault" for k, _ in rig.events)


def test_engine_stop_is_clean_and_idempotent(rig):
    rig.eng.start()
    time.sleep(0.1)
    rig.eng.stop(wait=3)
    assert not rig.eng.thread.is_alive()
    rig.eng.stop(wait=1)                                    # second stop: no error


def test_engine_pause_and_resume_reset_state(rig):
    for _ in range(6):
        rig.tick([face(320, 200, 80)])
    rig.eng.pause(60)
    assert rig.tick() == State.PAUSED
    rig.auth.who = "stranger"
    for _ in range(20):
        assert rig.tick([face(320, 200, 80)]) == State.PAUSED   # no decisions while paused
    rig.eng.resume()
    rig.tick()
    assert rig.eng.monitor.state != State.PAUSED and rig.eng.scorer.fresh_count(rig.clock.t) <= 1


def test_enrol_verify_throttle_and_revoke_through_auth(tmp_path):
    """Full profile lifecycle on the protected store: enrol, a run of failed confirmations is
    throttled (even with the right PIN), and revocation still requires a passing verification."""
    from periocular.system import PeriocularAuth

    class Emb:
        cfg = {"biohash_threshold": 0.6}

    auth = PeriocularAuth(embedder=Emb(), store=TemplateStore(str(tmp_path / "t.json")))
    owner = np.tile(OWNER_VEC, (5, 1))
    stranger = np.tile(STRANGER_VEC, (5, 1))
    assert auth.enrol("ana", "482913", owner) == 1
    assert auth.verify("ana", "482913", owner)["accepted"]
    for _ in range(5):
        assert not auth.verify("ana", "482913", stranger)["accepted"]
    r = auth.verify("ana", "482913", owner)
    assert not r["accepted"] and r["reason"] == "too many attempts" and r["retry_in"] > 0
    auth.store.attempts.clear()                               # the wait has passed
    auth.store.save()
    reopened = PeriocularAuth(embedder=Emb(), store=TemplateStore(str(tmp_path / "t.json")))
    assert reopened.verify("ana", "482913", owner)["accepted"]  # profile survives a reload
    assert not reopened.revoke("ana", "482913", stranger)["revoked"]
    assert reopened.revoke("ana", "482913", owner)["revoked"] and not reopened.exists("ana")


# =========================================================== looking away is not a stranger
def test_gaze_reads_iris_position():
    assert max(abs(v) for v in gaze(face(320, 200, 80))) < 0.01
    gx, gy = gaze(face(320, 200, 80, look=(0.3, 0.0)))
    assert abs(gx - 0.3) < 0.02 and abs(gy) < 0.02


def _confirm_owner(rig, n=16):
    for _ in range(n):
        st = rig.tick([face(320, 200, 80)])
    assert st == State.OWNER and len(rig.eng.owner_gazes) >= 10 and len(rig.eng.owner_poses) >= 10


def test_owner_glancing_aside_is_not_a_stranger(rig):
    """A sideways glance makes the real owner score like a stranger; it must not lock as one."""
    _confirm_owner(rig)
    rig.auth.who = "stranger"                         # what the eye region looks like mid-glance
    states = [rig.tick([face(320, 200, 80, look=(0.3, 0.0))]) for _ in range(40)]   # 10 s
    assert State.STRANGER not in states and rig.locked["calls"] == 0
    rig.auth.who = "owner"                            # looks back at the screen
    assert [rig.tick([face(320, 200, 80)]) for _ in range(6)][-1] == State.OWNER


def test_owner_turning_head_is_not_a_stranger(rig):
    _confirm_owner(rig)
    rig.auth.who = "stranger"
    rig.lm.pose = (0.0, 22.0)                         # head turned to a second monitor
    states = [rig.tick([face(320, 200, 80)]) for _ in range(40)]
    assert State.STRANGER not in states and rig.locked["calls"] == 0


def test_looking_away_for_long_still_locks_as_unverified(rig):
    _confirm_owner(rig)
    rig.auth.who = "stranger"
    for _ in range(4 * 65):
        rig.tick([face(320, 200, 80, look=(0.3, 0.0))])
        if rig.locked["calls"]:
            break
    ev = [e for e in rig.auth.store.events if e["event"] == "sentra_lock"]
    assert ev and ev[0]["reason"] != "stranger"


def test_facing_stranger_still_locks_fast(rig):
    _confirm_owner(rig)
    rig.auth.who = "stranger"
    for _ in range(30):
        rig.tick([face(320, 200, 80)])
    ev = [e for e in rig.auth.store.events if e["event"] == "sentra_lock"]
    assert ev and ev[0]["reason"] == "stranger"


def test_new_face_turned_away_gets_short_grace(rig):
    """Someone who sits down and keeps their head turned is never scored, so they must not
    get the full unverified_s: a new face has new_face_verify_s to be confirmed."""
    _confirm_owner(rig)
    for _ in range(6):                                # owner gets up (face gone 1.5 s)
        rig.tick([])
    rig.auth.who = "stranger"
    t0 = rig.clock.t
    for _ in range(4 * 30):
        rig.tick([face(320, 200, 80, look=(0.3, 0.0))])
        if rig.locked["calls"]:
            break
    assert rig.locked["calls"] == 1
    assert rig.clock.t - t0 <= rig.eng.cfg.new_face_verify_s + 1.0


def test_new_config_values_are_validated():
    from sentra.config import Config
    c = Config(max_gaze_dev=9.0, new_face_verify_s=-1).validate()
    assert c.max_gaze_dev <= 0.5 and c.new_face_verify_s >= 5.0
