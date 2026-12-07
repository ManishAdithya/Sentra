"""How big is the iris in a laptop webcam picture? The first step of the iris experiment.

Iris recognition needs enough pixels across the iris to see its texture. This tool measures
the iris diameter in pixels from a live webcam (or from image files) using the iris points
MediaPipe already finds (landmarks 468-477), plus a rough texture measure inside the iris.
No image is saved: only numbers are printed and, with --out, written to a JSON file.

    python -m research.iris_size --seconds 15            # webcam, sit as you normally do
    python -m research.iris_size --images "photos/*.jpg"
"""
import argparse
import glob
import json
import os
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

# MediaPipe face mesh iris points: centre, then four points on the iris edge
RIGHT_IRIS = [468, 469, 470, 471, 472]
LEFT_IRIS = [473, 474, 475, 476, 477]
HUMAN_IRIS_MM = 11.7          # average visible iris diameter of adults (fairly constant between people)


def _model_dir():
    """Use the models of this checkout, or of the main checkout when run from a git worktree."""
    for d in (os.path.join(HERE, "..", "models"), os.path.join(HERE, "..", "..", "..", "..", "models")):
        if os.path.exists(os.path.join(d, "face_landmarker.task")):
            return os.path.abspath(d)
    return None


def iris_diameter(pts, idx):
    """Diameter in pixels: the mean of the horizontal and vertical edge-to-edge distances."""
    c, a, b, d, e = (pts[i] for i in idx)
    return float((np.linalg.norm(a - d) + np.linalg.norm(b - e)) / 2), c


def texture(gray, centre, diameter):
    """Mean absolute Laplacian inside the iris disk (pupil excluded): how much fine detail the
    camera actually resolves there. Comparable between frames of the same camera only."""
    r = diameter / 2
    if r < 2:
        return 0.0
    x0, y0 = int(centre[0] - r), int(centre[1] - r)
    x1, y1 = int(centre[0] + r) + 1, int(centre[1] + r) + 1
    if x0 < 0 or y0 < 0 or x1 > gray.shape[1] or y1 > gray.shape[0]:
        return 0.0
    patch = gray[y0:y1, x0:x1].astype(np.float32)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    dist = np.hypot(xx - centre[0], yy - centre[1])
    ring = (dist <= r) & (dist >= 0.4 * r)                     # leave out the pupil
    lap = np.abs(cv2.Laplacian(patch, cv2.CV_32F))
    return float(lap[ring].mean()) if ring.any() else 0.0


def measure(frame, lm):
    pts = lm(frame)
    if pts is None or len(pts) < 478:
        return None
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    dr, cr = iris_diameter(pts, RIGHT_IRIS)
    dl, cl = iris_diameter(pts, LEFT_IRIS)
    return {"right_px": dr, "left_px": dl, "mean_px": (dr + dl) / 2,
            "eye_distance_px": float(np.linalg.norm(cr - cl)),
            "texture": (texture(gray, cr, dr) + texture(gray, cl, dl)) / 2}


def summarise(rows, frame_size):
    d = np.array([r["mean_px"] for r in rows])
    out = {"frames_with_face": len(rows), "frame_size": frame_size,
           "iris_diameter_px": {"median": float(np.median(d)), "p10": float(np.quantile(d, 0.1)),
                                "p90": float(np.quantile(d, 0.9))},
           "pixels_per_mm_at_iris": float(np.median(d) / HUMAN_IRIS_MM),
           "eye_distance_px_median": float(np.median([r["eye_distance_px"] for r in rows])),
           "iris_texture_median": float(np.median([r["texture"] for r in rows]))}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--seconds", type=float, default=15)
    ap.add_argument("--width", type=int, default=0, help="ask the camera for this width (e.g. 1920)")
    ap.add_argument("--images", help="glob of image files instead of the webcam")
    ap.add_argument("--out", help="write the summary to this JSON file")
    a = ap.parse_args(argv)

    import periocular.models as pm
    md = _model_dir()
    if md:
        pm.MODEL_DIR = md
    from periocular.detect import Landmarker
    lm = Landmarker()
    rows, size = [], None
    if a.images:
        for f in sorted(glob.glob(a.images)):
            im = cv2.imread(f)
            if im is None:
                continue
            size = [im.shape[1], im.shape[0]]
            r = measure(im, lm)
            if r:
                rows.append(r)
    else:
        cap = cv2.VideoCapture(a.camera, cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY)
        if a.width:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, a.width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, int(a.width * 9 / 16))
        print(f"Measuring for {a.seconds:.0f} s: sit as you normally do and look at the screen ...", flush=True)
        t_end = time.time() + a.seconds
        while time.time() < t_end:
            ok, frame = cap.read()
            if not ok:
                break
            size = [frame.shape[1], frame.shape[0]]
            r = measure(frame, lm)
            if r:
                rows.append(r)
        cap.release()
    lm.close()
    if not rows:
        print("No face found, nothing measured.")
        return 1
    s = summarise(rows, size)
    d = s["iris_diameter_px"]
    print(f"\nFrame size: {size[0]} x {size[1]} px, frames measured: {s['frames_with_face']}")
    print(f"Iris diameter: median {d['median']:.1f} px (10th-90th percentile {d['p10']:.1f} to {d['p90']:.1f})")
    print(f"That is about {s['pixels_per_mm_at_iris']:.2f} px per mm of iris "
          f"(distance between the eyes: {s['eye_distance_px_median']:.0f} px)")
    print(f"Iris texture (mean |Laplacian|, compare between cameras/settings): {s['iris_texture_median']:.2f}")
    if a.out:
        json.dump(s, open(a.out, "w"), indent=2)
        print("saved", a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
