"""Compute classical (LBP+HOG) and deep (DINOv2) descriptors for every LFW crop."""
import os, sys, time
import numpy as np
from joblib import Parallel, delayed
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from periocular.features import DeepDescriptor, describe  # noqa: E402

D = np.load("data/lfw_crops.npz")
os.makedirs("data/features", exist_ok=True)
deep = DeepDescriptor("models/dinov2_small.onnx")
for k in ["peri", "peri_mask", "face", "face_mask"]:
    t = time.time()
    f = f"data/features/{k}_classic.npy"
    if not os.path.exists(f):
        np.save(f, np.stack(Parallel(n_jobs=2, batch_size=64)(delayed(describe)(c) for c in D[k])).astype(np.float32))
    f = f"data/features/{k}_deep.npy"
    if not os.path.exists(f):
        np.save(f, deep(list(D[k])).astype(np.float32))
    print(k, f"{time.time() - t:.0f}s", flush=True)
