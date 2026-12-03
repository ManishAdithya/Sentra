"""Download (free, via scikit-learn) and preprocess LFW into aligned crops.

Produces data/lfw_crops.npz with, per image: periocular crop, face crop,
and the same two crops after a synthetic surgical mask is painted on the face.
"""
import argparse
import glob
import os
import sys
import time

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from periocular.detect import Landmarker, apply_synthetic_mask, face_crop, periocular_crop  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--min-images", type=int, default=4, help="keep people with at least this many images")
ap.add_argument("--data", default="data")
a = ap.parse_args()

root = os.path.join(a.data, "lfw_home", "lfw_funneled")
if not os.path.isdir(root):
    from sklearn.datasets import fetch_lfw_people
    print("Downloading LFW (~230 MB, free/public) ...")
    fetch_lfw_people(data_home=a.data, funneled=True, download_if_missing=True)

people = [p for p in sorted(os.listdir(root)) if len(glob.glob(os.path.join(root, p, "*.jpg"))) >= a.min_images]
files = [(p, f) for p in people for f in sorted(glob.glob(os.path.join(root, p, "*.jpg")))]
print(f"{len(people)} identities, {len(files)} images")

L = Landmarker()
out = {k: [] for k in ["peri", "face", "peri_mask", "face_mask", "label", "name", "path"]}
t0 = time.time()
miss = 0
for k, (p, f) in enumerate(files):
    im = cv2.imread(f)
    pts = L(im)
    if pts is None:
        miss += 1
        continue
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    gm = cv2.cvtColor(apply_synthetic_mask(im, pts), cv2.COLOR_BGR2GRAY)
    out["peri"].append(periocular_crop(g, pts)); out["face"].append(face_crop(g, pts))
    out["peri_mask"].append(periocular_crop(gm, pts)); out["face_mask"].append(face_crop(gm, pts))
    out["label"].append(people.index(p)); out["name"].append(p); out["path"].append(os.path.relpath(f, root))
    if k % 500 == 0:
        print(f"  {k}/{len(files)}  {time.time() - t0:.0f}s")
print(f"landmarks not found on {miss} images (dropped)")
np.savez_compressed(os.path.join(a.data, "lfw_crops.npz"), **{k: np.array(v) for k, v in out.items()})
L.close()
print("saved", os.path.join(a.data, "lfw_crops.npz"))
