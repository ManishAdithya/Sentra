"""LFW baseline with the full set of metrics, for the paper.

Same protocol as scripts/evaluate.py, so the numbers line up with the earlier results:
  * identity-disjoint splits: 70% of people train the projection, 30% are unseen test users;
    3 random splits, mean +/- std across them;
  * scenario "unmasked": clean template vs clean probe;
    scenario "masked": clean template vs probe with a synthetic surgical mask;
  * up to 3 images per test person form the template, the rest are probes.
New here:
  * every metric from research/metrics.py (TAR@FAR, accuracy, ...) and 95% confidence
    intervals from a subject-level bootstrap (split 0);
  * multi-image probes: the mean embedding of k probe images of the same person, a proxy
    for Sentra averaging k webcam frames (LFW has photos, not video, so this is optimistic
    about independence between frames and pessimistic about pose and lighting variation).

    python -m research.eval_lfw          (needs data/lfw_crops.npz and data/features/, see README)
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from periocular.features import Projector  # noqa: E402
from research import metrics as M  # noqa: E402

OUT = os.path.join("results", "research")
SPLITS = 3
K_FRAMES = (1, 2, 3)
N_BOOT = 200

SYSTEMS = {                                   # name: (modality, feature sets, trained with masked copies)
    "Periocular, LBP+HOG": ("peri", ["classic"], True),
    "Periocular, DINOv2": ("peri", ["deep"], True),
    "Periocular, fused (Sentra)": ("peri", ["classic", "deep"], True),
    "Face, fused, trained with masks": ("face", ["classic", "deep"], True),
    "Face, fused, conventional (no mask training)": ("face", ["classic", "deep"], False),
}
BOOTSTRAP = {"Periocular, fused (Sentra)", "Face, fused, conventional (no mask training)"}


def load():
    D = np.load("data/lfw_crops.npz")
    F = {f"{m}_{v}_{t}": np.load(f"data/features/{m}{'_mask' if v == 'mask' else ''}_{t}.npy")
         for m in ["peri", "face"] for v in ["clean", "mask"] for t in ["classic", "deep"]}
    return D["label"], F


def embed(F, y, tr, te, modality, feats, mask_aug):
    out = {"clean": [], "mask": []}
    for t in feats:
        if mask_aug:
            Xtr = np.r_[F[f"{modality}_clean_{t}"][tr], F[f"{modality}_mask_{t}"][tr]]
            ytr = np.r_[y[tr], y[tr]]
        else:
            Xtr, ytr = F[f"{modality}_clean_{t}"][tr], y[tr]
        P = Projector(sqrt=(t == "classic")).fit(Xtr, ytr)
        for v in out:
            out[v].append(P.transform(F[f"{modality}_{v}_{t}"][te]))
    unit = lambda z: z / np.linalg.norm(z, axis=1, keepdims=True)  # noqa: E731
    return {v: unit(np.hstack(p)) for v, p in out.items()}


def split_people(yt, seed, n_enrol=3):
    rng = np.random.default_rng(seed)
    enrol, probes = {}, {}
    for c in np.unique(yt):
        idx = rng.permutation(np.where(yt == c)[0])
        k = min(n_enrol, len(idx) - 1)
        enrol[c], probes[c] = idx[:k], idx[k:]
    return enrol, probes


def scores(E, yt, scenario, seed, k):
    """Template vs probe cosine scores. A probe = mean of k probe images of one person."""
    enrol, probes = split_people(yt, seed)
    users = np.array(sorted(enrol))
    T = np.stack([E["clean"][enrol[u]].mean(0) for u in users])
    T /= np.linalg.norm(T, axis=1, keepdims=True)
    V = E["clean" if scenario == "unmasked" else "mask"]
    P, who = [], []
    for u in users:
        idx = probes[u]
        for j in range(0, len(idx) - k + 1, k):               # non-overlapping groups of k
            p = V[idx[j:j + k]].mean(0)
            P.append(p / np.linalg.norm(p))
            who.append(u)
    P, who = np.array(P), np.array(who)
    S = P @ T.T
    G = who[:, None] == users[None]
    imp_subject = np.broadcast_to(who[:, None], S.shape)[~G]
    return S[G], S[~G], who, imp_subject


def main():
    y, F = load()
    os.makedirs(OUT, exist_ok=True)
    rows = []
    for split in range(SPLITS):
        ids = np.unique(y)
        np.random.default_rng(split).shuffle(ids)
        te = np.isin(y, ids[: int(0.3 * len(ids))])
        tr, yt = ~te, y[te]
        print(f"split {split}: {len(np.unique(y[tr]))} training people, {len(np.unique(yt))} unseen test people",
              flush=True)
        for name, (mod, feats, aug) in SYSTEMS.items():
            E = embed(F, y, tr, te, mod, feats, aug)
            for sc in ("unmasked", "masked"):
                for k in K_FRAMES:
                    g, i, gs, is_ = scores(E, yt, sc, split, k)
                    r = {"split": split, "system": name, "scenario": sc, "k": k, **M.verification_report(g, i)}
                    if split == 0 and name in BOOTSTRAP and k in (1, 3):
                        r["EER_CI95"] = M.bootstrap_ci(g, i, gs, is_, n_boot=N_BOOT)
                        r["TAR@FAR=1%_CI95"] = M.bootstrap_ci(
                            g, i, gs, is_, stat=lambda a, b: 1 - M.frr_at_far(a, b, 0.01)[0], n_boot=N_BOOT)
                    rows.append(r)
            print(f"  {name}: done", flush=True)

    # mean +/- std across splits
    keys = ["EER", "TAR@FAR=1%", "TAR@FAR=0.1%", "AUC", "d_prime", "accuracy_at_EER", "balanced_accuracy_at_EER",
            "n_genuine", "n_impostor"]
    table = []
    for name in SYSTEMS:
        for sc in ("unmasked", "masked"):
            for k in K_FRAMES:
                rs = [r for r in rows if r["system"] == name and r["scenario"] == sc and r["k"] == k]
                t = {"system": name, "scenario": sc, "k": k}
                for key in keys:
                    v = [r[key] for r in rs]
                    t[key] = float(np.mean(v))
                    t[key + "_std"] = float(np.std(v))
                ci = [r for r in rs if "EER_CI95" in r]
                if ci:
                    t["EER_CI95"], t["TAR@FAR=1%_CI95"] = ci[0]["EER_CI95"], ci[0]["TAR@FAR=1%_CI95"]
                table.append(t)
    json.dump({"protocol": __doc__, "table": table, "rows": rows}, open(os.path.join(OUT, "lfw_full_metrics.json"), "w"),
              indent=2, default=float)

    def pm(t, key, pct=True):
        m, s = t[key], t[key + "_std"]
        return f"{100 * m:.2f} ± {100 * s:.2f}%" if pct else f"{m:.3f} ± {s:.3f}"

    def ci(t, key):
        v = t.get(key)
        return f"{100 * v[0]:.1f} to {100 * v[1]:.1f}%" if v else ""

    L = ["# LFW baseline, full metrics", "",
         "Unseen test identities, 3 splits (mean ± std); 95% CI = subject-level bootstrap on split 0. "
         "k = probe images averaged per decision (a proxy for Sentra's frame averaging).", "",
         "| System | Probe | k | EER | EER 95% CI | TAR @ FAR 1% | TAR @ FAR 1%, 95% CI | TAR @ FAR 0.1% | AUC | d' "
         "| Accuracy @ EER thr. | Balanced acc. @ EER thr. |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for t in table:
        L.append(f"| {t['system']} | {t['scenario']} | {t['k']} | {pm(t, 'EER')} | {ci(t, 'EER_CI95')} | "
                 f"{pm(t, 'TAR@FAR=1%')} | {ci(t, 'TAR@FAR=1%_CI95')} | {pm(t, 'TAR@FAR=0.1%')} | "
                 f"{pm(t, 'AUC', False)} | {pm(t, 'd_prime', False)} | {pm(t, 'accuracy_at_EER')} | "
                 f"{pm(t, 'balanced_accuracy_at_EER')} |")
    L += ["", "Accuracy @ EER threshold counts every comparison, so it is dominated by the many impostor pairs; "
          "the balanced figure weights genuine and impostor comparisons equally."]
    open(os.path.join(OUT, "lfw_full_metrics.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
