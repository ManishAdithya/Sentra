"""Presentation-attack test for the blink liveness check.

Simulates an attacker holding a PRINTED PHOTO in front of the camera: each LFW still image
is shown for 5 s at 30 fps with hand-tremor jitter (rotation, scale, translation), lighting
flicker, sensor noise and slight perspective tilt. The full live pipeline (MediaPipe landmarks
-> EAR -> BlinkChallenge) is run on every frame. A secure system should pass ~0% of attacks.
"""
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from periocular.detect import Landmarker, eye_aspect_ratio  # noqa: E402
from periocular.liveness import BlinkChallenge  # noqa: E402

N, FPS, SECS = int(sys.argv[1]) if len(sys.argv) > 1 else 100, 30, 5.0
rng = np.random.default_rng(7)
root = "data/lfw_home/lfw_funneled"
D = np.load("data/lfw_crops.npz")
paths = rng.choice(D["path"], N, replace=False)


def jitter(img, t):
    h, w = img.shape[:2]
    ang = 2.5 * np.sin(2 * np.pi * 0.7 * t) + rng.normal(0, 0.6)
    s = 1 + 0.03 * np.sin(2 * np.pi * 0.4 * t) + rng.normal(0, 0.005)
    M = cv2.getRotationMatrix2D((w / 2, h / 2), ang, s)
    M[:, 2] += rng.normal(0, 2.5, 2) + [4 * np.sin(2 * np.pi * 0.5 * t), 3 * np.cos(2 * np.pi * 0.3 * t)]
    out = cv2.warpAffine(img, M, (w, h), borderMode=cv2.BORDER_REFLECT)
    d = 6 * np.sin(2 * np.pi * 0.25 * t)
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = np.float32([[d, 0], [w - d, d / 2], [w, h], [0, h - d / 2]])
    out = cv2.warpPerspective(out, cv2.getPerspectiveTransform(src, dst), (w, h), borderMode=cv2.BORDER_REFLECT)
    out = out.astype(np.float32) * (1 + 0.08 * np.sin(2 * np.pi * 1.3 * t)) + rng.normal(0, 4, out.shape)
    return np.clip(out, 0, 255).astype(np.uint8)


results, false_blinks = [], []
for k, p in enumerate(paths):
    img = cv2.resize(cv2.imread(os.path.join(root, p)), (500, 500))
    L = Landmarker(video=True)
    ch = BlinkChallenge(window_s=SECS, rng=np.random.default_rng(k))
    st, ts = "running", 0
    for f in range(int(FPS * SECS) + 2):
        t = f / FPS
        pts = L(jitter(img, t), int(t * 1000))
        if pts is not None:
            st = ch.update(float(eye_aspect_ratio(pts)), t)
        if st != "running":
            break
    if st == "running":
        st = ch.status(SECS + 1)
    L.close()
    results.append(st == "pass")
    false_blinks.append(ch.counter.blinks)
fb = np.array(false_blinks)
out = {"attacks": N, "attacks_accepted": int(np.sum(results)), "APCER": float(np.mean(results)),
       "images_with_any_false_blink": int((fb > 0).sum()), "mean_false_blinks": float(fb.mean())}
os.makedirs("results", exist_ok=True)
json.dump(out, open(f"results/liveness_attack{sys.argv[2] if len(sys.argv) > 2 else ''}.json", "w"), indent=2)
print(json.dumps(out, indent=2))
