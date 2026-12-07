"""Volunteer-study recorder helpers and analysis, on synthetic recordings (no camera, no models)."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from research import eval_volunteers as ev  # noqa: E402
from research import recorder as rc  # noqa: E402

DIM = 32


def fake_rows(seconds, fps=30, ear=0.3, closed=()):
    rows = []
    for k in range(int(seconds * fps)):
        t = k / fps
        e = 0.1 if any(a <= t < b for a, b in closed) else ear
        rows.append({"t": t, "face": True, "pose": (0.0, 0.0), "stim": (np.nan, np.nan),
                     "pts": np.zeros((478, 2), np.float32), "ear": e, "gaze": (0.0, 0.0), "iod": 100.0,
                     "q": (120.0, 20.0, 30.0), "q_ok": True, "rgb": np.ones((3, 3), np.float32)})
    return rows


def fake_task(identity, seconds, rng, noise=0.35, **kw):
    rows = fake_rows(seconds, **kw)
    emb_t = np.arange(0, seconds, 1 / rc.EMB_HZ)
    embs = [identity + noise * rng.standard_normal(DIM) for _ in emb_t]
    return rows, embs, emb_t


def write(root, subject, task, rows, embs, emb_t, marks=(), prompts=(), session=1, other=""):
    d = rc.pack(rows, embs, list(emb_t), [], list(marks), list(prompts), rows[-1]["t"])
    meta = {"subject": subject, "session": session, "other": other, "device": "test"}
    rc.save(os.path.join(root, subject, f"s{session}"), rc.TASKS[task], d, meta)


def make_study(root, n=6, seed=0):
    rng = np.random.default_rng(seed)
    ids = {f"V{i:03d}": rng.standard_normal(DIM) for i in range(1, n + 1)}
    for s, v in ids.items():
        for task, sec in (("enrol", 20), ("work", 30), ("mask", 20)):
            write(root, s, task, *fake_task(v, sec, rng))
        write(root, s, "print_photo", *fake_task(v, 10, rng, noise=0.2))          # the owner's own face
    # V001 sits, V002 takes over at t = 15 s
    a, b = fake_task(ids["V001"], 15, rng), fake_task(ids["V002"], 15, rng)
    rows = a[0] + [{**r, "t": r["t"] + 15} for r in b[0]]
    write(root, "V001", "swap", rows, a[1] + b[1], list(a[2]) + list(b[2] + 15), marks=[15.0], other="V002")
    return ids


def test_recorder_pack_and_save(tmp_path):
    rng = np.random.default_rng(1)
    rows, embs, emb_t = fake_task(rng.standard_normal(DIM), 2, rng)
    rows.append({"t": 2.1, "face": False, "pose": (np.nan, np.nan), "stim": (np.nan, np.nan)})
    write(str(tmp_path), "V009", "enrol", rows, embs, emb_t)
    z = np.load(tmp_path / "V009" / "s1" / "enrol.npz")
    assert z["landmarks"].shape == (61, 478, 2) and np.isnan(z["landmarks"][-1]).all()
    assert z["emb"].shape == (10, DIM) and "crops" not in z.files        # no images at the default level
    assert not z["face"][-1] and np.isnan(z["ear"][-1])


def test_patch_means_and_stimuli():
    frame = np.zeros((200, 200, 3), np.uint8)
    frame[:, :, 2] = 200                                              # red channel (BGR order)
    pts = np.tile(np.array([[100.0, 100.0]], np.float32), (478, 1))
    pts[rc.FOREHEAD] = [[80, 40], [100, 30], [120, 40], [120, 60], [100, 70], [80, 60]]
    m = rc.patch_means(frame, pts)
    assert np.allclose(m[0], (200, 0, 0)) and np.isnan(m[1]).all()     # degenerate cheek patch -> NaN
    assert rc.gaze_target(0.1, 30) == rc.gaze_target(1.4, 30) != rc.gaze_target(1.6, 30)
    p = rc.blink_prompts(30, seed=3)
    assert p == rc.blink_prompts(30, seed=3) and all(1 <= n <= 3 for _, n in p)
    assert all(b - a >= 4 for (a, _), (b, _) in zip(p, p[1:]))


def test_usable_skips_closed_eyes_and_turned_head():
    rng = np.random.default_rng(2)
    rows, embs, emb_t = fake_task(rng.standard_normal(DIM), 4, rng, closed=[(1.0, 2.0)])
    for r in rows:
        if r["t"] >= 3.0:
            r["pose"] = (0.0, 40.0)                                    # looking sideways
    d = rc.pack(rows, embs, list(emb_t), [], [], [], 4)
    ref = {"pose": np.array([0.0, 0.0]), "gaze": np.array([0.0, 0.0]), "ear": 0.3}
    k = ev.usable(d, ref)
    assert k[(emb_t < 1.0)].all() and not k[(emb_t >= 1.0) & (emb_t < 2.0)].any() and not k[emb_t >= 3.0].any()


def test_analysis_end_to_end(tmp_path):
    make_study(str(tmp_path))
    res = ev.analyse(ev.load(str(tmp_path)), n_boot=50)
    v = {r["condition"]: r for r in res["verification"]}
    assert {"all tasks, session 1", "work", "mask"} <= set(v)
    allr = v["all tasks, session 1"]
    assert allr["EER"] < 0.05 and allr["AUC"] > 0.99 and allr["subjects"] == 6
    assert "EER_CI95" in allr and allr["EER_CI95"][0] <= allr["EER"] + 1e-9
    att = {a["attack"]: a for a in res["attacks"]}
    assert att["print_photo"]["IAPMR@EER_thr"] > 0.9                 # the matcher alone is fooled by the owner's face
    (sw,) = res["swaps"]
    assert sw["other"] == "V002" and sw["detect_s"] is not None and 0 < sw["detect_s"] <= 3.0
    md = ev.report(res)
    assert "Seat swaps" in md and "print_photo" in md


def test_second_look_fixes_glasses(tmp_path):
    rng = np.random.default_rng(4)
    ids = {f"V{i:03d}": rng.standard_normal(DIM) for i in range(1, 5)}
    specs = 3.0 * rng.standard_normal(DIM)                             # glasses change the eye region a lot
    for s, v in ids.items():
        write(str(tmp_path), s, "enrol", *fake_task(v, 20, rng))
        write(str(tmp_path), s, "enrol_glasses", *fake_task(v + specs, 20, rng))
        write(str(tmp_path), s, "work", *fake_task(v, 20, rng))
        write(str(tmp_path), s, "glasses", *fake_task(v + specs, 20, rng))
    res = ev.analyse(ev.load(str(tmp_path)), n_boot=20)
    g = {r["task"]: r for r in res["genuine"]}
    assert "enrol_glasses" not in g                                    # an enrolment, not a test
    assert g["glasses"]["FRR@deployed_one_look"] > 0.9 and g["glasses"]["FRR@deployed"] < 0.1
    assert g["work"]["FRR@deployed"] < 0.1
    v = {r["condition"]: r for r in res["verification"]}
    assert v["glasses, one look only"]["EER"] > v["glasses"]["EER"]
