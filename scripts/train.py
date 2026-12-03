"""Fit the deployed periocular projections on ALL LFW training people and write models/config.json.

The decision threshold comes from results/results.json (evaluate.py): the BioHash similarity
at which an impostor who has STOLEN the user's key/PIN is accepted only ~1% of the time.
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from periocular.features import Projector  # noqa: E402

y = np.load("data/lfw_crops.npz")["label"]
feats = ["classic", "deep"]
for t in feats:
    X = np.r_[np.load(f"data/features/peri_{t}.npy"), np.load(f"data/features/peri_mask_{t}.npy")]
    P = Projector(sqrt=(t == "classic")).fit(X, np.r_[y, y])
    P.save(f"models/proj_{t}.npz")
    print(f"proj_{t}: {X.shape[1]}-D descriptor -> {P.transform(X[:1]).shape[1]}-D embedding")

res = json.load(open("results/results.json"))["biohash"]
cfg = {"features": feats, "biohash_bits": 1024,
       "biohash_threshold": round(res["threshold_stolen_FAR1%"], 4),
       "threshold_note": "BioHash similarity at ~1% FAR when the impostor also holds the user's PIN (worst case)",
       "trained_on": f"LFW periocular crops, {len(np.unique(y))} identities, {len(y)} images (+ synthetic masks)"}
json.dump(cfg, open("models/config.json", "w"), indent=2)
print(json.dumps(cfg, indent=2))
