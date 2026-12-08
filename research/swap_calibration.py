"""How far does one person's eye-region embedding drift within a session, and how far apart are two
different people? Sets Sentra's swap check (Config.swap_similarity).

    python -m research.swap_calibration [--root data/volunteers] [--out results/research]

Same person: in each genuine volunteer recording, every scoring window (6 usable embeddings, as
Sentra scores them) is compared with a running reference of that person built from the earlier
windows of the same recording (the way the engine keeps one while guarding). Light changes
mid-session are covered by also comparing the end of each recording with the start of the
next one recorded that day (e.g. work -> dim).

Different people: LFW eye crops, embedded with the deployed model. Windows of 6 images of one
person against the reference (mean of 6 other images) of another person. LFW photos come from
different cameras and lighting, so this is easier than two people at one desk; the
volunteer study's "swap" task measures the real case.
"""
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from research.eval_volunteers import load, reference_pose, usable, windows  # noqa: E402

ATTACKS = {"screen_photo", "screen_video", "mask"}
ALPHA = 0.2                              # running-reference update weight (matches the engine)


def genuine_scores(recs):
    within, across = [], []
    by_subject = {}
    for r in recs:
        if r["kind"] != "genuine" or r["task"] in ATTACKS:
            continue
        by_subject.setdefault((r["subject"], r["session"]), []).append(r)
    for key, rs in by_subject.items():
        enrol = next((r for r in rs if r["task"] == "enrol"), rs[0])
        ref = reference_pose(enrol)
        rs = sorted(rs, key=lambda r: r["meta"].get("date", "") + str(r["data"]["t"][0] if len(r["data"]["t"]) else 0))
        last_ref = None
        for r in rs:
            W, _ = windows(r["data"], usable(r["data"], ref))
            if not len(W):
                continue
            if last_ref is not None:
                across.append({"task": r["task"], "cos": float(W[0] @ last_ref)})
            run = W[0].copy()
            for w in W[1:]:
                within.append({"task": r["task"], "cos": float(w @ (run / np.linalg.norm(run)))})
                run = (1 - ALPHA) * run + ALPHA * w
            last_ref = run / np.linalg.norm(run)
    return within, across


def lfw_impostor(n_people=150, seed=0):
    from periocular.system import Embedder
    z = np.load("data/lfw_crops.npz")
    peri, label = z["peri"], z["label"]
    ids, counts = np.unique(label, return_counts=True)
    ids = ids[counts >= 12]
    rng = np.random.default_rng(seed)
    ids = rng.choice(ids, min(n_people, len(ids)), replace=False)
    emb = Embedder()
    refs, wins = {}, {}
    for i in ids:
        idx = rng.permutation(np.where(label == i)[0])[:12]
        E = emb(list(peri[idx]))
        E = E / np.linalg.norm(E, axis=1, keepdims=True)
        a, b = E[:6].mean(0), E[6:].mean(0)
        refs[i], wins[i] = a / np.linalg.norm(a), b / np.linalg.norm(b)
    same = [float(wins[i] @ refs[i]) for i in ids]
    diff = [float(wins[i] @ refs[j]) for i in ids for j in ids if i != j]
    return same, diff


def pct(x, q):
    return round(float(np.percentile(x, q)), 3) if len(x) else None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="data/volunteers")
    ap.add_argument("--out", default="results/research")
    a = ap.parse_args(argv)
    within, across = genuine_scores(load(a.root))
    lfw_same, lfw_diff = lfw_impostor()
    w = [d["cos"] for d in within]
    x = [d["cos"] for d in across]
    res = {
        "same_person_within_recording": {"n": len(w), "min": pct(w, 0), "p1": pct(w, 1), "p5": pct(w, 5),
                                         "median": pct(w, 50)},
        "same_person_next_recording": {"n": len(x), "values": {d["task"]: round(d["cos"], 3) for d in across}},
        "lfw_same_person": {"n": len(lfw_same), "p5": pct(lfw_same, 5), "median": pct(lfw_same, 50)},
        "lfw_different_people": {"n": len(lfw_diff), "median": pct(lfw_diff, 50), "p95": pct(lfw_diff, 95),
                                 "p99": pct(lfw_diff, 99), "max": pct(lfw_diff, 100)},
    }
    for thr in (0.70, 0.75, 0.80, 0.85, 0.90):
        res[f"at_{thr:.2f}"] = {"same_person_flagged": round(float(np.mean(np.array(w) < thr)), 4) if w else None,
                                "next_recording_flagged": round(float(np.mean(np.array(x) < thr)), 4) if x else None,
                                "different_people_missed": round(float(np.mean(np.array(lfw_diff) >= thr)), 4)}
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "swap_calibration.json"), "w") as f:
        json.dump(res, f, indent=2)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
