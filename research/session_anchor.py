"""Session-anchored vs enrolment-only verification against lookalikes.

    python -m research.session_anchor [--root data/volunteers] [--out results/research]

Hypothesis: a person's eye-region embedding varies far less within one session than between
enrolment and a later session (new light, glasses, mask). So comparing the person in the seat
with the owner *as seen earlier in this session* separates the owner from a lookalike better
than comparing with the enrolment template.

Owner side: every genuine volunteer recording after enrolment, cut into Sentra's scoring windows
(mean of 6 usable embeddings). Each window is scored two ways:
  A. enrolment: cosine to the enrolment template (what single-check systems do);
  B. session anchor: cosine to a running reference built from the earlier windows of the same
     recording (Sentra's swap check; slow update so it follows light, not a new person).
Lookalike side: the K LFW identities whose eyes are closest to the owner's enrolment template
(the hardest of 610 people for this owner), windows of 6 images each, scored against
  A. the enrolment template, and
  B. the owner's session anchor at the end of each recording (the moment a swap would happen).
Both arms use the same embeddings and the same impostors; only the reference changes.
"""
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from research.eval_volunteers import load, reference_pose, usable, windows  # noqa: E402

ATTACKS = {"screen_photo", "screen_video", "mask_attack"}
ALPHA = 0.2          # per window of 6 frames, ~ the engine's 0.05 per frame


def unit(v):
    return v / (np.linalg.norm(v) + 1e-12)


def owner_scores(recs, subject):
    rs = [r for r in recs if r["subject"] == subject and r["kind"] == "genuine" and r["task"] not in ATTACKS]
    enrol = next(r for r in rs if r["task"] == "enrol")
    ref = reference_pose(enrol)
    k = usable(enrol["data"], ref)
    tmpl = unit(enrol["data"]["emb"][k].mean(0))
    rows, anchors = [], {}
    for r in rs:
        if r["task"] == "enrol":
            continue
        W, _ = windows(r["data"], usable(r["data"], ref))
        if len(W) < 2:
            continue
        run = W[0].copy()
        for w in W[1:]:
            rows.append({"task": r["task"], "enrol": float(w @ tmpl), "anchor": float(w @ unit(run))})
            run = (1 - ALPHA) * run + ALPHA * w
        anchors[r["task"]] = unit(run)
    return tmpl, rows, anchors


def lookalikes(tmpl, k=20, per=6, seed=0):
    from periocular.system import Embedder
    z = np.load("data/lfw_crops.npz")
    peri, label, name = z["peri"], z["label"], z["name"]
    ids, counts = np.unique(label, return_counts=True)
    ids = ids[counts >= per]
    rng = np.random.default_rng(seed)
    emb = Embedder()
    # screen every identity with up to `per` images, keep the K closest to the owner
    first = {}
    for i in ids:
        idx = rng.permutation(np.where(label == i)[0])[:per]
        first[i] = unit(emb(list(peri[idx])).mean(0))
    near = sorted(ids, key=lambda i: -float(first[i] @ tmpl))[:k]
    out = []
    for i in near:
        rest = np.where(label == i)[0]
        idx = rng.permutation(rest)
        for s in range(0, len(idx) - per + 1, per):         # every full window of this person
            out.append({"id": int(i), "name": str(name[idx[s]]) if name.ndim else str(i),
                        "vec": unit(emb(list(peri[idx[s:s + per]])).mean(0))})
    return out, len(ids)


def sep(gen, imp):
    """EER and AUC between owner (high) and lookalike (low) scores."""
    gen, imp = np.asarray(gen), np.asarray(imp)
    ts = np.unique(np.concatenate([gen, imp]))
    best = (1.0, None)
    for t in ts:
        frr, far = np.mean(gen < t), np.mean(imp >= t)
        if max(frr, far) < best[0]:
            best = (max(frr, far), float(t))
    auc = float(np.mean(gen[:, None] > imp[None, :]) + 0.5 * np.mean(gen[:, None] == imp[None, :]))
    return {"eer": round(best[0], 4), "threshold": round(best[1], 3), "auc": round(auc, 4),
            "owner_min": round(float(gen.min()), 3), "owner_median": round(float(np.median(gen)), 3),
            "lookalike_max": round(float(imp.max()), 3), "lookalike_median": round(float(np.median(imp)), 3),
            "gap": round(float(gen.min() - imp.max()), 3)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="data/volunteers")
    ap.add_argument("--out", default="results/research")
    ap.add_argument("--k", type=int, default=20)
    a = ap.parse_args(argv)
    recs = load(a.root)
    res = {}
    for subject in sorted({r["subject"] for r in recs}):
        tmpl, rows, anchors = owner_scores(recs, subject)
        imps, n_ids = lookalikes(tmpl, a.k)
        g_en = [r["enrol"] for r in rows]
        g_an = [r["anchor"] for r in rows]
        i_en = [float(v["vec"] @ tmpl) for v in imps]
        i_an = [float(v["vec"] @ anc) for v in imps for anc in anchors.values()]
        per_task = {}
        for t in sorted({r["task"] for r in rows}):
            e = [r["enrol"] for r in rows if r["task"] == t]
            n = [r["anchor"] for r in rows if r["task"] == t]
            per_task[t] = {"windows": len(e), "enrol_median": round(float(np.median(e)), 3),
                           "enrol_min": round(float(min(e)), 3), "anchor_median": round(float(np.median(n)), 3),
                           "anchor_min": round(float(min(n)), 3),
                           "lookalike_max_vs_this_anchor": round(float(max(v["vec"] @ anchors[t] for v in imps)), 3)}
        res[subject] = {"owner_windows": len(rows), "lookalike_ids": a.k, "screened_ids": n_ids,
                        "lookalike_windows": len(imps),
                        "enrolment_only": sep(g_en, i_en), "session_anchored": sep(g_an, i_an),
                        "per_task": per_task}
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "session_anchor.json"), "w") as f:
        json.dump(res, f, indent=2)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
