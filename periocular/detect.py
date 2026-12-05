"""Face landmark detection, periocular alignment/cropping, eye aspect ratio, synthetic masks."""
import os
import cv2
import numpy as np
import mediapipe as mp
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision


R_EYE = [33, 160, 158, 133, 153, 144]
L_EYE = [362, 385, 387, 263, 373, 380]
LOWER_FACE = [323, 361, 288, 397, 365, 379, 378, 400, 377, 152, 148, 176, 149, 150, 136, 172, 58, 132, 93, 205, 197, 425]

PERI_SIZE = (192, 80)
FACE_SIZE = (128, 160)


class Landmarker:
    """Wraps MediaPipe FaceLandmarker (478 3-D landmarks)."""

    def __init__(self, video=False, model_path=None, num_faces=1, head_pose=False):
        from .models import ensure
        model_path = model_path or ensure("face_landmarker.task")
        mode = vision.RunningMode.VIDEO if video else vision.RunningMode.IMAGE
        opts = vision.FaceLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=os.path.abspath(model_path)),
            running_mode=mode, num_faces=num_faces,
            min_face_detection_confidence=0.4, min_face_presence_confidence=0.4,
            min_tracking_confidence=0.3,      # keep following a face as it tilts down (phone)
            output_facial_transformation_matrixes=head_pose)
        self.lm = vision.FaceLandmarker.create_from_options(opts)
        self.video = video
        self.last_poses = []                  # (pitch, yaw) in degrees per face, if head_pose=True

    def detect_all(self, bgr, ts_ms=0):
        """Landmarks of every detected face (up to num_faces), as a list of (478, 2) arrays.
        With head_pose=True, self.last_poses holds the matching (pitch, yaw) angles."""
        img = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
        res = self.lm.detect_for_video(img, ts_ms) if self.video else self.lm.detect(img)
        h, w = bgr.shape[:2]
        mats = getattr(res, "facial_transformation_matrixes", None) or []
        self.last_poses = [_pitch_yaw(np.asarray(m)) for m in mats]
        return [np.array([[p.x * w, p.y * h] for p in f], dtype=np.float32) for f in res.face_landmarks]

    def __call__(self, bgr, ts_ms=0):
        faces = self.detect_all(bgr, ts_ms)
        return faces[0] if faces else None

    def close(self):
        self.lm.close()


def _pitch_yaw(m):
    """Head pitch (nodding) and yaw (turning) in degrees from a 4x4 face transformation matrix."""
    r = m[:3, :3]
    pitch = np.degrees(np.arctan2(r[2, 1], r[2, 2]))
    yaw = np.degrees(np.arcsin(np.clip(-r[2, 0], -1, 1)))
    return float(pitch), float(yaw)


def eye_centers(pts):
    return pts[R_EYE].mean(0), pts[L_EYE].mean(0)


def _aligned(gray, pts, out_size, width_iod, center_shift_iod):
    """Rotate so the eyes are horizontal and scale so the inter-ocular distance (IOD) is fixed."""
    r, l = eye_centers(pts)
    d = np.linalg.norm(l - r)
    ang = np.degrees(np.arctan2(l[1] - r[1], l[0] - r[0]))
    W, H = out_size
    s = W / (width_iod * d)
    c = (r + l) / 2
    M = cv2.getRotationMatrix2D((float(c[0]), float(c[1])), ang, s)
    M[0, 2] += W / 2 - c[0]
    M[1, 2] += H / 2 - c[1] - center_shift_iod * d * s
    return cv2.warpAffine(gray, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def periocular_crop(gray, pts):
    """Both eyes + eyebrows + upper nose bridge: 2.2 IOD wide, 0.92 IOD high, 192x80 px."""
    return _aligned(gray, pts, PERI_SIZE, 2.2, -0.10)


def face_crop(gray, pts):
    """Whole-face crop (baseline for comparison): 2.0 IOD wide, 2.5 IOD high, 128x160 px."""
    return _aligned(gray, pts, FACE_SIZE, 2.0, 0.45)


def ear(pts, idx):
    p = pts[idx]
    return (np.linalg.norm(p[1] - p[5]) + np.linalg.norm(p[2] - p[4])) / (2 * np.linalg.norm(p[0] - p[3]) + 1e-6)


def eye_aspect_ratio(pts):
    return (ear(pts, R_EYE) + ear(pts, L_EYE)) / 2


IRIS_CENTERS = (468, 473)                 # present in the 478-point FaceLandmarker output
EYE_CORNERS = ((33, 133), (362, 263))     # each pair runs left to right in the image


def gaze(pts):
    """Where the eyes point, from the iris centre's place between the eye corners:
    (horizontal, vertical) in eye widths, (0, 0) = centred. Averaged over both eyes.
    None when the landmark set has no iris points."""
    if len(pts) < 478:
        return None
    irises = [pts[i] for i in IRIS_CENTERS]
    out = []
    for a, b in EYE_CORNERS:
        p, q = pts[a], pts[b]
        mid = (p + q) / 2
        iris = min(irises, key=lambda c: float(np.linalg.norm(c - mid)))   # the iris inside this eye
        axis = q - p
        w = float(np.linalg.norm(axis)) + 1e-6
        u = axis / w
        d = iris - mid
        out.append((float(d @ u) / w, float(d[0] * -u[1] + d[1] * u[0]) / w))
    return tuple(float(v) for v in np.mean(out, axis=0))


def apply_synthetic_mask(bgr, pts, color=(235, 225, 210)):
    """Paints a surgical-mask-shaped polygon over the lower face (nose bridge to chin)."""
    out = bgr.copy()
    poly = pts[LOWER_FACE].astype(np.int32)
    cv2.fillPoly(out, [cv2.convexHull(poly)], color, lineType=cv2.LINE_AA)
    return out


def preprocess(gray):
    """Photometric normalisation: CLAHE to reduce lighting differences."""
    return cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4)).apply(gray)
