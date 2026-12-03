"""Full evaluation on LFW (free, public).

Protocol
  * Identity-disjoint split: 70% of people train the projection, 30% are UNSEEN test users.
  * Repeated over 3 random splits; mean +/- std reported.
  * Scenario A "unmasked": all clean test images compared pairwise.
  * Scenario B "masked probe": enrol on clean images, verify on images with a synthetic mask.
  * Systems: periocular vs whole face, each with classical (LBP+HOG), deep (DINOv2) and fused features.
Security
  * BioHash cancelable templates: normal scenario, stolen-key scenario, revocability/unlinkability.
Outputs go to results/.
"""
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from scipy.stats import norm  # noqa: E402
from sklearn.metrics import roc_auc_score, roc_curve  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from periocular import biohash as bh  # noqa: E402
from periocular.features import Projector  # noqa: E402

OUT = "results"
os.makedirs(OUT, exist_ok=True)
D = np.load("data/lfw_crops.npz")
y = D["label"]
F = {f"{m}_{v}_{t}": np.load(f"data/features/{m}{'_mask' if v == 'mask' else ''}_{t}.npy")
     for m in ["peri", "face"] for v in ["clean", "mask"] for t in ["classic", "deep"]}


def metrics(gen, imp):
    s = np.r_[gen, imp]
    lab = np.r_[np.ones(len(gen)), np.zeros(len(imp))]
    far, tar, thr = roc_curve(lab, s)
    frr = 1 - tar
    k = np.argmin(np.abs(far - frr))
    def frr_at(f): return float(frr[np.searchsorted(far, f, side="right") - 1])
    dp = abs(gen.mean() - imp.mean()) / np.sqrt((gen.var() + imp.var()) / 2)
    return {"EER": float((far[k] + frr[k]) / 2), "thr_EER": float(thr[k]), "FRR@FAR1%": frr_at(0.01),
            "FRR@FAR0.1%": frr_at(0.001), "AUC": float(roc_auc_score(lab, s)), "d'": float(dp)}, (far, frr)


def embed(tr, te, modality, feats, mask_aug=True):
    """Fit projections on training people (clean, + masked copies if mask_aug), embed test images."""
    out = {"clean": [], "mask": []}
    for t in feats:
        if mask_aug:
            Xtr, ytr = np.r_[F[f"{modality}_clean_{t}"][tr], F[f"{modality}_mask_{t}"][tr]], np.r_[y[tr], y[tr]]
        else:
            Xtr, ytr = F[f"{modality}_clean_{t}"][tr], y[tr]
        P = Projector(sqrt=(t == "classic")).fit(Xtr, ytr)
        for v in out:
            out[v].append(P.transform(F[f"{modality}_{v}_{t}"][te]))
    return {v: (lambda z: z / np.linalg.norm(z, axis=1, keepdims=True))(np.hstack(p)) for v, p in out.items()}


def enrol_probe_split(yt, n_enrol=3, seed=0):
    """Per test person: up to 3 images form the enrolment template, the rest are probes."""
    rng = np.random.default_rng(seed)
    enrol, probe = {}, []
    for c in np.unique(yt):
        idx = rng.permutation(np.where(yt == c)[0])
        k = min(n_enrol, len(idx) - 1)
        enrol[c] = idx[:k]
        probe += list(idx[k:])
    return enrol, np.array(probe)


def scores(E, yt, scenario, seed):
    """Template-vs-probe scores. A: clean vs clean. B: clean template vs masked probe."""
    enrol, probe = enrol_probe_split(yt, seed=seed)
    users = np.array(sorted(enrol))
    T = np.stack([E["clean"][enrol[u]].mean(0) for u in users])
    T /= np.linalg.norm(T, axis=1, keepdims=True)
    Pr = E["clean" if scenario == "A" else "mask"][probe]
    S = Pr @ T.T
    G = yt[probe][:, None] == users[None]
    return S[G], S[~G], (T, Pr, users, yt[probe])


SYSTEMS = [("Face", "face", ["classic"], True), ("Face", "face", ["deep"], True),
           ("Face", "face", ["classic", "deep"], True), ("Face", "face", ["classic", "deep"], False),
           ("Periocular", "peri", ["classic"], True), ("Periocular", "peri", ["deep"], True),
           ("Periocular", "peri", ["classic", "deep"], True), ("Periocular", "peri", ["classic", "deep"], False)]
NAMES = {("classic",): "LBP+HOG", ("deep",): "DINOv2", ("classic", "deep"): "Fusion"}

rows, curves, bio = [], {}, []
for split in range(3):
    ids = np.unique(y)
    np.random.default_rng(split).shuffle(ids)
    te = np.isin(y, ids[: int(0.3 * len(ids))])
    tr = ~te
    yt = y[te]
    print(f"split {split}: train {len(np.unique(y[tr]))} people / {tr.sum()} imgs, "
          f"test {len(np.unique(yt))} unseen people / {te.sum()} imgs", flush=True)
    for name, mod, feats, aug in SYSTEMS:
        E = embed(tr, te, mod, feats, aug)
        fname = NAMES[tuple(feats)] + ("" if aug else ", no mask training")
        for sc in "AB":
            g, i, extra = scores(E, yt, sc, split)
            m, c = metrics(g, i)
            rows.append({"split": split, "system": f"{name} ({fname})", "scenario": sc,
                         "genuine": len(g), "impostor": len(i), **m})
            if split == 0:
                curves[(name, fname, sc)] = (c, g, i)
            if name == "Periocular" and len(feats) == 2 and aug and sc == "B":
                bio.append(extra)
    print("  done", flush=True)

# ---------- summary table ----------
keys = ["EER", "FRR@FAR1%", "FRR@FAR0.1%", "AUC", "d'"]
summary = {}
for r in rows:
    summary.setdefault((r["system"], r["scenario"]), []).append(r)
table = []
for (s, sc), rs in summary.items():
    table.append({"system": s, "scenario": {"A": "unmasked", "B": "masked probe"}[sc],
                  "genuine_pairs": rs[0]["genuine"], "impostor_pairs": rs[0]["impostor"],
                  **{k: [float(np.mean([r[k] for r in rs])), float(np.std([r[k] for r in rs]))] for k in keys},
                  "thr_EER": float(np.mean([r["thr_EER"] for r in rs]))})

# ---------- cancelable template (BioHash) analysis on periocular fusion, masked probes ----------
def biohash_eval(T, Pr, users, yp, rng):
    """Each user gets a secret key -> projection Q_u. Template = sign(Q_u t_u)."""
    d = T.shape[1]
    Q = {u: bh.projection(int(rng.integers(2**62)), d) for u in users}
    Qnew = {u: bh.projection(int(rng.integers(2**62)), d) for u in users}
    col = {u: k for k, u in enumerate(users)}
    TB = np.stack([(Q[u] @ T[k] > 0) for k, u in enumerate(users)])
    TBnew = np.stack([(Qnew[u] @ T[k] > 0) for k, u in enumerate(users)])
    own = np.stack([(Q[py] @ p > 0) for p, py in zip(Pr, yp)])
    sim_own = 1 - (own[:, None, :] != TB[None]).mean(-1)
    G = yp[:, None] == users[None]
    gen, imp_norm = sim_own[G], sim_own[~G]
    stolen = np.stack([1 - ((Pr @ Q[u].T > 0) != TB[k]).mean(-1) for k, u in enumerate(users)], 1)
    imp_stolen = stolen[~G]
    pseudo = np.array([1 - np.mean(own[j] != TBnew[col[py]]) for j, py in enumerate(yp)])
    return gen, imp_norm, imp_stolen, pseudo


rng = np.random.default_rng(42)
bres = []
for split, (T, Pr, users, yp) in enumerate(bio):
    sub = rng.choice(len(Pr), size=min(800, len(Pr)), replace=False)
    gen, imp_n, imp_s, pseudo = biohash_eval(T, Pr[sub], users, yp[sub], rng)
    S = Pr[sub] @ T.T
    G = yp[sub][:, None] == users[None]
    mr, _ = metrics(S[G], S[~G])
    mn, _ = metrics(gen, imp_n)
    ms, cs = metrics(gen, imp_s)
    mp, _ = metrics(gen, pseudo)
    bres.append({"raw": mr, "normal": mn, "stolen": ms, "revoked": mp,
                 "pseudo_mean": float(pseudo.mean()), "imp_mean": float(imp_n.mean())})
    if split == 0:
        bcurves = (gen, imp_n, imp_s, pseudo, S[G], S[~G], ms)

# deployment threshold: worst case (stolen key), operating point FAR ~ 1 %
g0, _, is0 = bcurves[0], None, bcurves[2]
thr_stolen_far1 = float(np.quantile(is0, 0.99))
bsum = {k: {m: [float(np.mean([b[k][m] for b in bres])), float(np.std([b[k][m] for b in bres]))]
            for m in ["EER", "FRR@FAR1%", "AUC", "d'"]} for k in ["raw", "normal", "stolen", "revoked"]}
bsum["pseudo_genuine_similarity_mean"] = float(np.mean([b["pseudo_mean"] for b in bres]))
bsum["impostor_similarity_mean"] = float(np.mean([b["imp_mean"] for b in bres]))
bsum["threshold_stolen_FAR1%"] = thr_stolen_far1
bsum["FRR_at_that_threshold"] = float((g0 < thr_stolen_far1).mean())
bsum["threshold_stolen_EER"] = bcurves[6]["thr_EER"]

json.dump({"table": table, "biohash": bsum, "rows": rows}, open(f"{OUT}/results.json", "w"), indent=2)

# ---------- figures ----------
plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False})
C = {"Face": "#c0504d", "Periocular": "#1f6fb4"}
LS = {"LBP+HOG": ":", "DINOv2": "--", "Fusion": "-", "Fusion, no mask training": "-."}

fig, axs = plt.subplots(1, 2, figsize=(11, 5.2), sharey=True)
for ax, sc, title in zip(axs, "AB", ["Unmasked probes", "Masked probes (enrolled without mask)"]):
    for (name, feat, s), ((far, frr), g, i) in curves.items():
        if s != sc:
            continue
        ax.plot(norm.ppf(np.clip(far, 1e-4, 1 - 1e-4)), norm.ppf(np.clip(frr, 1e-4, 1 - 1e-4)),
                color=C[name], ls=LS[feat], lw=1.8, label=f"{name} – {feat}")
    t = [0.001, 0.01, 0.05, 0.2, 0.5]
    ax.set_xticks(norm.ppf(t), [f"{v:.1%}" for v in t]); ax.set_yticks(norm.ppf(t), [f"{v:.1%}" for v in t])
    ax.set_xlim(norm.ppf([0.0005, 0.6])); ax.set_ylim(norm.ppf([0.005, 0.6]))
    ax.plot(norm.ppf([0.0005, 0.6]), norm.ppf([0.0005, 0.6]), color="#aaa", lw=0.8)
    ax.set_title(title); ax.set_xlabel("False Accept Rate"); ax.grid(alpha=0.3)
axs[0].set_ylabel("False Reject Rate")
h, l = axs[0].get_legend_handles_labels()
fig.legend(h, l, loc="lower center", ncol=4, fontsize=8, frameon=False)
fig.suptitle("DET curves on LFW (unseen test identities); grey diagonal = EER line")
fig.tight_layout(rect=(0, 0.1, 1, 1)); fig.savefig(f"{OUT}/det_curves.png", dpi=160); plt.close(fig)

T = {(r["system"], r["scenario"]): r["EER"] for r in table}
bars = [("Face\n(conventional,\ntrained w/o masks)", "Face (Fusion, no mask training)"),
        ("Face\n(retrained\nwith masks)", "Face (Fusion)"),
        ("Periocular\n(this work)", "Periocular (Fusion)")]
fig, ax = plt.subplots(figsize=(7.5, 4))
x = np.arange(len(bars))
for off, sc, col, lab in [(-0.18, "unmasked", "#7f9fbf", "no mask"), (0.18, "masked probe", "#1f4e79", "wearing a mask")]:
    v = np.array([T[(k, sc)] for _, k in bars])
    ax.bar(x + off, v[:, 0] * 100, 0.36, yerr=v[:, 1] * 100, color=col, label=lab, capsize=3)
    for xi, vi in zip(x + off, v[:, 0]):
        ax.text(xi, vi * 100 + 1, f"{vi*100:.1f}%", ha="center", fontsize=9)
ax.set_xticks(x, [b for b, _ in bars]); ax.set_ylabel("Equal Error Rate (%)  — lower is better")
ax.set_title("Effect of face masks on verification error (LFW, 3 splits)"); ax.legend(frameon=False)
fig.tight_layout(); fig.savefig(f"{OUT}/mask_effect.png", dpi=160); plt.close(fig)

fig, axs = plt.subplots(1, 2, figsize=(11, 3.8))
for ax, name in zip(axs, ["Face", "Periocular"]):
    for sc, col, lab in [("A", "#2e7d32", "genuine (unmasked)"), ("B", "#ef6c00", "genuine (masked)")]:
        _, g, i = curves[(name, "Fusion", sc)]
        ax.hist(g, 60, density=True, alpha=0.5, color=col, label=lab)
    ax.hist(curves[(name, "Fusion", "B")][2], 60, density=True, alpha=0.4, color="#555", label="impostor")
    ax.set_title(f"{name} (fusion): score distributions"); ax.set_xlabel("cosine similarity"); ax.legend(frameon=False, fontsize=8)
fig.tight_layout(); fig.savefig(f"{OUT}/score_distributions.png", dpi=160); plt.close(fig)

gen, imp_n, imp_s, pseudo, rg, ri, _ = bcurves
fig, axs = plt.subplots(1, 2, figsize=(11, 3.8))
b = np.linspace(0.2, 1, 65)
axs[0].hist(gen, b, density=True, alpha=0.55, color="#2e7d32", label="genuine (own key)")
axs[0].hist(imp_s, b, density=True, alpha=0.45, color="#c62828", label="impostor with STOLEN key")
axs[0].hist(imp_n, b, density=True, alpha=0.45, color="#555", label="impostor with own key")
axs[0].axvline(thr_stolen_far1, color="k", ls="--", lw=1); axs[0].text(thr_stolen_far1 + 0.01, axs[0].get_ylim()[1] * 0.9, "threshold", fontsize=8)
axs[0].set_title("BioHash (1024-bit) similarity"); axs[0].set_xlabel("1 − normalised Hamming distance"); axs[0].legend(frameon=False, fontsize=8)
axs[1].hist(gen, b, density=True, alpha=0.55, color="#2e7d32", label="genuine (same key)")
axs[1].hist(pseudo, b, density=True, alpha=0.5, color="#6a1b9a", label="same person, REVOKED / new key")
axs[1].set_title("Revocability & unlinkability"); axs[1].set_xlabel("1 − normalised Hamming distance"); axs[1].legend(frameon=False, fontsize=8)
fig.tight_layout(); fig.savefig(f"{OUT}/biohash_security.png", dpi=160); plt.close(fig)

# ---------- markdown summary ----------
def f(v, pct=True): return f"{v[0]*100:.2f} ± {v[1]*100:.2f}%" if pct else f"{v[0]:.3f} ± {v[1]:.3f}"
L = ["| System | Scenario | EER | FRR @ FAR 1% | AUC | d' |", "|---|---|---|---|---|---|"]
for r in table:
    dp = r["d'"]
    L.append(f"| {r['system']} | {r['scenario']} | {f(r['EER'])} | {f(r['FRR@FAR1%'])} | {f(r['AUC'], False)} | {f(dp, False)} |")
L += ["", "| Template scenario | EER | FRR @ FAR 1% |", "|---|---|---|"]
for k, lab in [("raw", "Unprotected embedding (cosine)"), ("normal", "BioHash, impostor uses own key"),
               ("stolen", "BioHash, impostor has STOLEN key"), ("revoked", "Old vs reissued template (same person)")]:
    L.append(f"| {lab} | {f(bsum[k]['EER'])} | {f(bsum[k]['FRR@FAR1%'])} |")
L += ["", f"Deployment threshold (stolen-key FAR 1%): {thr_stolen_far1:.4f}, "
      f"FRR at that threshold on LFW: {bsum['FRR_at_that_threshold']:.2%}",
      f"Mean similarity, same person after revocation: {bsum['pseudo_genuine_similarity_mean']:.3f} "
      f"(impostor mean {bsum['impostor_similarity_mean']:.3f})"]
open(f"{OUT}/results.md", "w").write("\n".join(L) + "\n")
print("\n".join(L))
