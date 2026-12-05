"""Image-quality gate for the eye region, applied before a frame is scored.

A dark, washed-out or blurred eye crop produces an embedding that matches nobody well, so it
would look like a stranger. Such frames are reported as "not scored, poor image" instead:
they can't confirm the owner and can't start the stranger timer. The unverified timer still
runs, so bad light can never keep a screen open indefinitely.

The checks only read the crop; the crop handed to the embedder is unchanged, so enrolled
templates stay valid."""
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class Quality:
    ok: bool
    reason: str = ""                 # "", "dark", "bright", "blur", "flat", "small"
    brightness: float = 0.0
    sharpness: float = 0.0
    contrast: float = 0.0


def assess(gray_crop, iod_px, min_iod_px=45.0, dark=35.0, bright=225.0, min_contrast=6.0, min_sharp=6.0):
    """Thresholds only reject clear extremes; they need checking against real webcam footage
    (see SECURITY.md). Too strict a gate would leave the owner unscored and locked out.
    gray_crop: aligned periocular crop (uint8, any size)."""
    g = gray_crop.astype(np.float32)
    mean = float(g.mean())
    contrast = float(g.std())
    clipped_hi = float((gray_crop >= 250).mean())
    lap = cv2.Laplacian(gray_crop, cv2.CV_32F)
    # normalise sharpness by contrast so dim-but-sharp images aren't called blurred
    sharp = float(lap.std()) / max(contrast, 1.0) * 40.0
    q = Quality(True, "", mean, sharp, contrast)
    if iod_px < min_iod_px:
        q.ok, q.reason = False, "small"
    elif mean < dark:
        q.ok, q.reason = False, "dark"
    elif mean > bright or clipped_hi > 0.4:
        q.ok, q.reason = False, "bright"
    elif contrast < min_contrast:
        q.ok, q.reason = False, "flat"
    elif sharp < min_sharp:
        q.ok, q.reason = False, "blur"
    return q


def scene_brightness(gray_frame):
    """Mean brightness of a downscaled frame (for 'the room went dark')."""
    small = cv2.resize(gray_frame, (64, 48), interpolation=cv2.INTER_AREA)
    return float(small.mean())
