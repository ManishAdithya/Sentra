"""Webcam ownership and health.

One CameraSource owns the device. A dedicated capture thread calls cap.read() and keeps only the
newest frame with the (monotonic) time it arrived, so a driver that hangs inside read() can never
freeze the guard loop: the engine simply sees the frame getting old and reports a camera problem.

Health signals the engine reads every tick:
  * age of the newest frame (no frames -> disconnected, disabled, busy or hung),
  * open failures (permission denied, in use by another app, no such camera),
  * frozen output: frames that stay pixel-identical for frozen_s. A real sensor always adds a
    little noise, so a still person in a still room still changes a few grey levels per frame;
    an exactly repeated image means the stream is stuck or synthetic.
"""
import threading
import time

import cv2
import numpy as np

from . import winapi

OK, STARTING, NO_FRAMES, OPEN_FAILED, FROZEN = "ok", "starting", "no_frames", "open_failed", "frozen"

MESSAGES = {
    NO_FRAMES: "The camera stopped sending pictures. Is it unplugged, switched off or in use by another app?",
    OPEN_FAILED: "Sentra can't open the camera. Check that it's connected, that camera access is allowed in "
                 "Windows privacy settings, and that no other app is using it.",
    FROZEN: "The camera keeps sending the same picture. It may be frozen or a virtual camera.",
}


def open_capture(index):
    backend = cv2.CAP_DSHOW if winapi.IS_WINDOWS else cv2.CAP_ANY
    cap = cv2.VideoCapture(index, backend)
    if not cap.isOpened() and backend != cv2.CAP_ANY:
        cap = cv2.VideoCapture(index)
    if cap.isOpened():
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    return cap


def list_cameras(max_index=5, opener=open_capture):
    """Indices of cameras that open and return a frame. Slow (opens each device): call it off
    the UI thread and never while guarding."""
    found = []
    for i in range(max_index):
        cap = opener(i)
        try:
            if cap.isOpened() and cap.read()[0]:
                found.append(i)
        finally:
            cap.release()
    return found


class FrozenDetector:
    """Flags a stream whose frames stay identical (to within a hair) for frozen_s seconds."""

    def __init__(self, frozen_s=6.0, still_level=0.08):
        self.frozen_s, self.still_level = frozen_s, still_level
        self.prev = None
        self.still_since = None

    def reset(self):
        self.prev, self.still_since = None, None

    def update(self, frame, t):
        """Returns True while the stream looks frozen."""
        g = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame, (80, 60),
                       interpolation=cv2.INTER_AREA).astype(np.int16)
        diff = None if self.prev is None else float(np.abs(g - self.prev).mean())
        self.prev = g
        if diff is None:
            return False
        if diff <= self.still_level:
            self.still_since = t if self.still_since is None else self.still_since
        else:
            self.still_since = None
        return self.still_since is not None and t - self.still_since >= self.frozen_s


class CameraSource:
    """Owns one camera. start() / stop() from the engine thread; latest() any time."""

    def __init__(self, index, clock=time.monotonic, opener=open_capture, max_open_attempts=3):
        self.index, self.clock, self.opener = index, clock, opener
        self.max_open_attempts = max_open_attempts
        self._lock = threading.Lock()
        self._frame, self._t, self._seq = None, None, 0
        self._stop = threading.Event()
        self._thread = None
        self.status = STARTING
        self.started_at = None
        self.open_failures = 0
        self.reads_failed = 0

    # ---------- lifecycle ----------
    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop = threading.Event()
        self._frame, self._t = None, None
        self.status, self.started_at, self.reads_failed = STARTING, self.clock(), 0
        self._thread = threading.Thread(target=self._loop, args=(self._stop,), name="sentra-camera", daemon=True)
        self._thread.start()

    def stop(self, wait=2.0):
        """Ask the capture thread to release the camera. If the driver is hung inside read()
        the thread is abandoned (it is a daemon) after `wait` seconds."""
        self._stop.set()
        th, self._thread = self._thread, None
        if th is not None and th is not threading.current_thread():
            th.join(timeout=wait)
        with self._lock:
            self._frame, self._t = None, None

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def _loop(self, stop):
        cap = None
        try:
            attempts = 0
            while not stop.is_set():
                cap = self.opener(self.index)
                if cap.isOpened():
                    break
                cap.release()
                cap = None
                attempts += 1
                self.open_failures += 1
                if attempts >= self.max_open_attempts:
                    self.status = OPEN_FAILED
                    return
                stop.wait(0.8)
            while not stop.is_set():
                ok, frame = cap.read()
                if stop.is_set():
                    break
                if not ok or frame is None:
                    self.reads_failed += 1
                    if self.reads_failed >= 15:            # the device is gone; let the engine reopen it
                        self.status = NO_FRAMES
                        return
                    stop.wait(0.1)
                    continue
                self.reads_failed = 0
                with self._lock:
                    self._frame, self._t, self._seq = frame, self.clock(), self._seq + 1
        finally:
            if cap is not None:
                cap.release()

    # ---------- reading ----------
    def latest(self):
        """(frame, capture time, sequence number) of the newest frame, or (None, None, seq)."""
        with self._lock:
            return self._frame, self._t, self._seq

    def health(self, now, timeout_s):
        """OK, STARTING, NO_FRAMES or OPEN_FAILED (frozen output is judged by the engine)."""
        if self.status == OPEN_FAILED:
            return OPEN_FAILED
        _, t, _ = self.latest()
        if t is None:
            if self.status == NO_FRAMES or not self.running:
                return NO_FRAMES
            # opening a camera can take a few seconds (DirectShow); count from start
            return STARTING if now - (self.started_at or now) < timeout_s + 2.0 else NO_FRAMES
        return OK if now - t <= timeout_s else NO_FRAMES
