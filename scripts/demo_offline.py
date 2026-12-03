"""Offline demo / self-test (no webcam). Also a backup for the presentation.

Usage
  python scripts/demo_offline.py                       # scripted scenario on LFW people
  python scripts/demo_offline.py --enrol a.jpg b.jpg --probe c.jpg [--pin 1234]   # your own photos
"""
import argparse
import os
import sys
import tempfile

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from periocular.detect import Landmarker, apply_synthetic_mask  # noqa: E402
from periocular.system import PeriocularAuth, TemplateStore  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--enrol", nargs="*")
ap.add_argument("--probe", nargs="*")
ap.add_argument("--pin", default="1234")
ap.add_argument("--mask-probe", action="store_true", help="paint a synthetic mask on the probe")
a = ap.parse_args()

L = Landmarker()
auth = PeriocularAuth(store=TemplateStore(os.path.join(tempfile.mkdtemp(), "templates.json")))
print(f"threshold = {auth.threshold:.4f}\n")


def load(paths, mask=False):
    g, p = [], []
    for f in paths:
        im = cv2.imread(f)
        pts = L(im)
        if pts is None:
            print(f"  no face found in {f}"); continue
        if mask:
            im = apply_synthetic_mask(im, pts)
        g.append(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)); p.append(pts)
    return auth.embed_frames(g, p)


def show(label, r):
    print(f"  {label:<58} score={r['score']:.3f}  ->  {'ACCEPT' if r['accepted'] else 'REJECT'} ({r['reason']})")


if a.enrol:
    auth.enrol("me", a.pin, load(a.enrol))
    for f in a.probe or []:
        show(os.path.basename(f), auth.verify("me", a.pin, load([f], a.mask_probe)))
    sys.exit()

root = "data/lfw_home/lfw_funneled"
if not os.path.exists("data/lfw_crops.npz"):
    sys.exit("The built-in scenario uses LFW: run  python scripts/prepare_lfw.py  first, "
             "or pass your own photos with --enrol/--probe.")
D = np.load("data/lfw_crops.npz")
ppl = ["Tony_Blair", "Colin_Powell", "Serena_Williams"]
imgs = {p: sorted(os.path.join(root, x) for x in D["path"] if x.startswith(p + "/")) for p in ppl}
A, B, C = ppl
print(f"Enrol {A} (3 photos, PIN 1111) and {B} (3 photos, PIN 2222)")
auth.enrol(A, "1111", load(imgs[A][:3]))
auth.enrol(B, "2222", load(imgs[B][:3]))
print("Stored template record (no image, no embedding):", {k: v for k, v in auth.store.db[A].items()}, "\n")
show(f"{A}: new photo, correct PIN", auth.verify(A, "1111", load(imgs[A][10:11])))
show(f"{A}: new photo WITH MASK, correct PIN", auth.verify(A, "1111", load(imgs[A][12:13], mask=True)))
show(f"{A}: new photo, WRONG PIN", auth.verify(A, "9999", load(imgs[A][10:11])))
show(f"{B} pretending to be {A} (knows {A}'s PIN)", auth.verify(A, "1111", load(imgs[B][5:6])))
show(f"{C} pretending to be {A} (knows {A}'s PIN)", auth.verify(A, "1111", load(imgs[C][0:1])))
show(f"{A}: correct face + PIN but liveness FAILED (photo)", auth.verify(A, "1111", load(imgs[A][10:11]), live=False))
try:
    auth.enrol(A, "6666", load(imgs[B][:3]))
except PermissionError as e:
    print(f"\n  {B} tries to re-enrol under {A}'s username       ->  REFUSED ({e})")
r = auth.revoke(A, "1111", load(imgs[B][5:6]))
print(f"  {B} tries to revoke {A} (knows the PIN)              ->  {'REVOKED' if r['revoked'] else 'REFUSED'} ({r['reason']})")
old = auth.store.db[A]["template"]
r = auth.revoke(A, "1111", load(imgs[A][10:11]))
print(f"  {A} revokes own template after verifying           ->  {'REVOKED' if r['revoked'] else 'REFUSED'} ({r['reason']})")
auth.enrol(A, "1111", load(imgs[A][:3]))
new = auth.store.db[A]["template"]
diff = np.mean(np.unpackbits(np.frombuffer(bytes.fromhex(old), np.uint8)) != np.unpackbits(np.frombuffer(bytes.fromhex(new), np.uint8)))
print(f"\nRevoked & reissued {A}: same photos, same PIN, new salt -> {diff:.0%} of template bits changed")
show(f"{A}: after reissue, new photo", auth.verify(A, "1111", load(imgs[A][10:11])))
