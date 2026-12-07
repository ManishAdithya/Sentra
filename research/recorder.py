"""Guided webcam recorder for the volunteer study (see research/PROTOCOL.md).

    python -m research.recorder --subject V001 --session 1 [--level features|crops|video]
    python -m research.recorder --subject V001 --tasks swap --other V002
    python -m research.recorder --subject V001 --tasks print_photo,screen_photo,screen_video

Every task is saved as data/volunteers/<subject>/s<session>/<task>.npz plus <task>.json:
  per frame (camera rate): time, landmarks (478 x 2, NaN when no face), head pitch/yaw,
    eye aspect ratio, gaze, inter-ocular distance, crop quality, mean RGB of three skin
    patches (forehead, both cheeks; for pulse), the on-screen stimulus;
  ~5 per second: the deployed Sentra embedding of the eye region (+ the grey crop at --level crops);
  operator marks (M key) and prompts (blink requests).
No pictures are kept at the default level. --level video also writes <task>.mp4.

Keys: SPACE start, M mark a moment, R redo the task, S skip it, Q quit.
--camera may be a video file (for testing); --auto starts each task without waiting for SPACE.
"""
import argparse
import json
import os
import subprocess
import sys
import time
import zlib
from dataclasses import dataclass

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from periocular.detect import Landmarker, eye_aspect_ratio, eye_centers, gaze, periocular_crop  # noqa: E402
from sentra import quality  # noqa: E402

ROOT = os.path.join("data", "volunteers")
EMB_HZ = 5.0
WIN = "Sentra study recorder"

# skin patches for remote photoplethysmography (pulse from tiny colour changes)
FOREHEAD = [109, 10, 338, 337, 151, 108]
CHEEK_A = [117, 118, 101, 36, 205, 187, 123]
CHEEK_B = [346, 347, 330, 266, 425, 411, 352]
PATCHES = (FOREHEAD, CHEEK_A, CHEEK_B)

READING = ("Sentra keeps checking that the person at the screen is the owner. It looks only at the "
           "eye region, so it keeps working when you wear a mask. Read this text at your normal pace, "
           "as if you were working. If you reach the end, start again from the top. Webcams are now "
           "built into almost every laptop, which makes continuous checks cheap. The question for this "
           "study is how reliable such checks are with ordinary cameras and ordinary rooms.")


@dataclass
class Task:
    name: str
    seconds: float
    instruction: str
    kind: str = "genuine"          # genuine | attack | swap
    stimulus: str = ""             # "" | reading | gaze | blink


TASKS = {t.name: t for t in [
    Task("enrol", 20, "Look at the screen normally. Keep still-ish, blink as usual."),
    Task("enrol_glasses", 20, "Second look: glasses ON if you just enrolled without them (OFF if with them). "
                              "Look at the screen. Afterwards go back to how you were. S = skip (no glasses)."),
    Task("work", 60, "Read the text on the screen at your normal pace, as if working.", stimulus="reading"),
    Task("gaze", 30, "Keep your head still and follow the dot with your eyes.", stimulus="gaze"),
    Task("blink", 30, "Blink when the screen asks you to, as many times as it says.", stimulus="blink"),
    Task("phone", 20, "Look down at a phone in your lap for about 10 seconds, then back at the screen."),
    Task("glance", 20, "Turn to look at something beside you for a few seconds, then back. Repeat once."),
    Task("glasses", 30, "Glasses OFF if you wear them (or ON if you have some). Look at the screen."),
    Task("mask", 30, "Put on a face mask covering nose and mouth. Look at the screen."),
    Task("dim", 30, "Operator: dim the room (ceiling light off). Volunteer: look at the screen."),
    Task("leave", 30, "Stand up and walk away. Come back after about 10 s. Operator: press M on return."),
    Task("swap", 40, "Owner sits normally. After ~15 s the other person takes the seat. Operator: press M "
                     "at the switch.", kind="swap"),
    # attacks show the moving dot too: a live person follows it, a photo or a replayed video can't
    Task("print_photo", 20, "Operator: hold the printed photo in front of the camera, moving it a little.",
         kind="attack", stimulus="gaze"),
    Task("screen_photo", 20, "Operator: show the photo full-screen on a phone or tablet.", kind="attack",
         stimulus="gaze"),
    Task("screen_video", 20, "Operator: replay the video on a phone or tablet.", kind="attack", stimulus="gaze"),
    Task("cutout", 20, "Operator: hold the eye-cut photo over your own eyes; follow the dot with your eyes.",
         kind="attack", stimulus="gaze"),
]}
GENUINE = ["enrol", "enrol_glasses", "work", "gaze", "blink", "phone", "glance", "glasses", "mask", "dim", "leave"]


# ---------------------------------------------------------------- per-frame features
def patch_means(frame, pts):
    """Mean R, G, B of each skin patch, (3, 3); NaN for a patch outside the frame."""
    out = np.full((3, 3), np.nan, np.float32)
    h, w = frame.shape[:2]
    for k, idx in enumerate(PATCHES):
        poly = pts[idx].astype(np.int32)
        x0, y0 = np.maximum(poly.min(0), 0)
        x1, y1 = np.minimum(poly.max(0) + 1, (w, h))
        if x1 - x0 < 2 or y1 - y0 < 2:
            continue
        m = np.zeros((y1 - y0, x1 - x0), np.uint8)
        cv2.fillPoly(m, [poly - (x0, y0)], 1)
        if m.sum() < 4:
            continue
        b, g, r = (frame[y0:y1, x0:x1][m.astype(bool)].mean(0))
        out[k] = (r, g, b)
    return out


def gaze_target(t, seconds, seed=7):
    """Dot position (x, y in 0..1) at time t: 12 fixations of 1.5 s on a fixed random sequence
    (same for every volunteer), then a smooth circular pursuit for the rest of the task."""
    rng = np.random.default_rng(seed)
    pts = rng.uniform(0.1, 0.9, size=(12, 2))
    if t < 18:
        return tuple(pts[min(int(t / 1.5), 11)])
    a = 2 * np.pi * (t - 18) / 6.0
    return 0.5 + 0.3 * np.cos(a), 0.5 + 0.3 * np.sin(a)


def blink_prompts(seconds, seed):
    """(time, number of blinks) requests, every 4-6 s, 1-3 blinks each."""
    rng = np.random.default_rng(seed)
    t, out = 3.0, []
    while t < seconds - 3:
        out.append((t, int(rng.integers(1, 4))))
        t += float(rng.uniform(4, 6))
    return out


class Recorder:
    def __init__(self, cam, embedder, level, auto=False, show=True, screen=(1280, 720)):
        self.cam, self.emb, self.level, self.auto, self.show = cam, embedder, level, auto, show
        self.screen = screen
        self.lm = Landmarker(video=True, num_faces=1, head_pose=True)
        self.start, self.ts = time.monotonic(), 0          # MediaPipe needs increasing timestamps

    # -------------------------------------------------- screen
    def _canvas(self, lines, frame=None, dot=None, big=None):
        W, H = self.screen
        c = np.full((H, W, 3), 245, np.uint8)
        if frame is not None:
            pv = cv2.resize(frame, (240, int(240 * frame.shape[0] / frame.shape[1])))
            c[H - pv.shape[0] - 10:H - 10, W - 250:W - 10] = pv
        y = 50
        for ln in lines:
            for part in _wrap(ln, 70):
                cv2.putText(c, part, (40, y), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (40, 40, 40), 2, cv2.LINE_AA)
                y += 36
        if big:
            cv2.putText(c, big, (W // 2 - 200, H // 2), cv2.FONT_HERSHEY_SIMPLEX, 2.0, (20, 90, 200), 4, cv2.LINE_AA)
        if dot is not None:
            cv2.circle(c, (int(dot[0] * W), int(dot[1] * H)), 14, (30, 30, 220), -1, cv2.LINE_AA)
            cv2.circle(c, (int(dot[0] * W), int(dot[1] * H)), 3, (255, 255, 255), -1, cv2.LINE_AA)
        return c

    def _key(self, img, wait=1):
        if not self.show:
            return -1
        cv2.imshow(WIN, img)
        return cv2.waitKey(wait) & 0xFF

    def _read(self):
        ok, frame = self.cam.read()
        return frame if ok else None

    def wait_start(self, task, header):
        if self.auto:
            return "go"
        while True:
            frame = self._read()
            k = self._key(self._canvas([header, "", f"Next: {task.name} ({task.seconds:.0f} s)", task.instruction,
                                        "", "SPACE start    S skip    Q quit"], frame))
            if k == ord(" "):
                return "go"
            if k in (ord("s"), ord("S")):
                return "skip"
            if k in (ord("q"), ord("Q"), 27):
                return "quit"

    # -------------------------------------------------- one task
    def record(self, task, video_path=None, seed=0):
        prompts = blink_prompts(task.seconds, seed) if task.stimulus == "blink" else []
        rows, embs, emb_t, crops, marks = [], [], [], [], []
        writer = None
        t0 = time.monotonic()
        next_emb = 0.0
        frame_t_prev = None
        while True:
            frame = self._read()
            t = time.monotonic() - t0
            if frame is None:
                if self.auto or t - (frame_t_prev or 0.0) > 5.0:   # end of a test video / camera stopped
                    break
                continue
            if t >= task.seconds:
                break
            if video_path and writer is None:
                h, w = frame.shape[:2]
                writer = cv2.VideoWriter(video_path, cv2.VideoWriter_fourcc(*"mp4v"), 30, (w, h))
            if writer is not None:
                writer.write(frame)
            self.ts = max(int((time.monotonic() - self.start) * 1000), self.ts + 1)
            faces = self.lm.detect_all(frame, self.ts)
            pose = self.lm.last_poses[0] if faces and self.lm.last_poses else (np.nan, np.nan)
            stim = (np.nan, np.nan)
            row = {"t": t, "face": bool(faces), "pose": pose, "stim": stim}
            if task.stimulus == "gaze":
                row["stim"] = stim = gaze_target(t, task.seconds)
            if faces:
                pts = faces[0]
                r, l = eye_centers(pts)
                iod = float(np.linalg.norm(l - r))
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                crop = periocular_crop(gray, pts)
                q = quality.assess(crop, iod)
                g = gaze(pts)
                row.update(pts=pts, ear=float(eye_aspect_ratio(pts)), gaze=g if g else (np.nan, np.nan), iod=iod,
                           q=(q.brightness, q.sharpness, q.contrast), q_ok=q.ok, rgb=patch_means(frame, pts))
                if t >= next_emb:
                    next_emb = t + 1.0 / EMB_HZ
                    if self.emb is not None:
                        embs.append(self.emb([crop])[0])
                    emb_t.append(t)
                    if self.level in ("crops", "video"):
                        crops.append(crop)
            rows.append(row)
            frame_t_prev = t

            # operator screen
            lines = [f"{task.name}: {task.instruction}", f"{task.seconds - t:4.1f} s left    "
                     f"face: {'yes' if faces else 'NO'}    M mark    R redo    Q quit"]
            big, dot = None, None
            if task.stimulus == "reading":
                lines += ["", *[READING]]
            elif task.stimulus == "gaze":
                dot = stim
            elif task.stimulus == "blink":
                cur = [n for (pt, n) in prompts if pt <= t < pt + 2.0]
                big = f"Blink {cur[0]}x now" if cur else None
            k = self._key(self._canvas(lines, frame, dot, big))
            if k in (ord("m"), ord("M")):
                marks.append(t)
            elif k in (ord("r"), ord("R")):
                if writer is not None:
                    writer.release()
                return "redo", None
            elif k in (ord("q"), ord("Q"), 27):
                if writer is not None:
                    writer.release()
                return "quit", None
        if writer is not None:
            writer.release()
        return "ok", pack(rows, embs, emb_t, crops, marks, prompts, frame_t_prev)


def _wrap(text, n):
    words, out, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > n:
            out.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    return out + ([cur] if cur else [])


def pack(rows, embs, emb_t, crops, marks, prompts, duration):
    """Per-frame rows -> arrays (NaN where there was no face)."""
    n = len(rows)
    nan2 = (np.nan, np.nan)
    d = {
        "t": np.array([r["t"] for r in rows], np.float64),
        "face": np.array([r["face"] for r in rows], bool),
        "pose": np.array([r["pose"] for r in rows], np.float32).reshape(n, 2),
        "stim": np.array([r["stim"] for r in rows], np.float32).reshape(n, 2),
        "landmarks": np.stack([r["pts"].astype(np.float16) if "pts" in r else np.full((478, 2), np.nan, np.float16)
                               for r in rows]) if n else np.zeros((0, 478, 2), np.float16),
        "ear": np.array([r.get("ear", np.nan) for r in rows], np.float32),
        "gaze": np.array([r.get("gaze", nan2) for r in rows], np.float32).reshape(n, 2),
        "iod": np.array([r.get("iod", np.nan) for r in rows], np.float32),
        "quality": np.array([r.get("q", (np.nan,) * 3) for r in rows], np.float32).reshape(n, 3),
        "quality_ok": np.array([r.get("q_ok", False) for r in rows], bool),
        "rgb": np.stack([r.get("rgb", np.full((3, 3), np.nan, np.float32)) for r in rows])
        if n else np.zeros((0, 3, 3), np.float32),
        "emb": np.array(embs, np.float32),
        "emb_t": np.array(emb_t, np.float64),
        "marks": np.array(marks, np.float64),
        "prompts": np.array(prompts, np.float64).reshape(-1, 2),
    }
    if crops:
        d["crops"] = np.stack(crops).astype(np.uint8)
    return d


def git_rev():
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              timeout=5).stdout.strip()
    except Exception:
        return ""


def save(folder, task, data, meta):
    os.makedirs(folder, exist_ok=True)
    np.savez_compressed(os.path.join(folder, f"{task.name}.npz"), **data)
    t = data["t"]
    fps = (len(t) - 1) / (t[-1] - t[0]) if len(t) > 1 and t[-1] > t[0] else 0.0
    meta = {**meta, "task": task.name, "kind": task.kind, "seconds": task.seconds,
            "frames": int(len(t)), "fps": round(float(fps), 2),
            "face_rate": round(float(data["face"].mean()), 3) if len(t) else 0.0,
            "embeddings": int(len(data["emb"])), "marks": data["marks"].round(2).tolist()}
    with open(os.path.join(folder, f"{task.name}.json"), "w") as f:
        json.dump(meta, f, indent=2)
    return meta


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--subject", required=True, help="volunteer code, e.g. V001 (the person being impersonated "
                                                     "for attack tasks)")
    ap.add_argument("--session", type=int, default=1)
    ap.add_argument("--tasks", default=",".join(GENUINE), help=f"comma list from: {', '.join(TASKS)}")
    ap.add_argument("--other", default="", help="code of the second person in a swap task")
    ap.add_argument("--level", choices=["features", "crops", "video"], default="features")
    ap.add_argument("--device", default="", help="laptop / webcam model, for the paper's device table")
    ap.add_argument("--glasses", choices=["yes", "no", ""], default="")
    ap.add_argument("--camera", default="0", help="camera index, or a video file for testing")
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--auto", action="store_true", help="no SPACE between tasks (testing)")
    ap.add_argument("--no-window", action="store_true", help="record without showing anything (testing)")
    ap.add_argument("--no-embed", action="store_true", help="skip the embedding (testing without models)")
    ap.add_argument("--time-scale", type=float, default=1.0, help="multiply task lengths (testing)")
    a = ap.parse_args(argv)

    if not a.subject.replace("_", "").isalnum():
        ap.error("--subject must be a code like V001 (letters and digits only), never a name")
    names = [s.strip() for s in a.tasks.split(",") if s.strip()]
    bad = [s for s in names if s not in TASKS]
    if bad:
        ap.error(f"unknown task(s): {', '.join(bad)}")
    if "swap" in names and not a.other:
        ap.error("a swap task needs --other (the code of the person who takes the seat)")

    src = int(a.camera) if a.camera.isdigit() else a.camera
    cam = cv2.VideoCapture(src, cv2.CAP_DSHOW) if isinstance(src, int) and sys.platform == "win32" \
        else cv2.VideoCapture(src)
    if isinstance(src, int):
        cam.set(cv2.CAP_PROP_FRAME_WIDTH, a.width)
        cam.set(cv2.CAP_PROP_FRAME_HEIGHT, a.width * 3 // 4)
    if not cam.isOpened():
        sys.exit(f"Can't open camera {a.camera}")
    emb = None
    if not a.no_embed:
        from periocular.system import Embedder
        emb = Embedder()

    show = not a.no_window
    if show:
        cv2.namedWindow(WIN, cv2.WINDOW_NORMAL)
        cv2.setWindowProperty(WIN, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)
    rec = Recorder(cam, emb, a.level, auto=a.auto, show=show)
    folder = os.path.join(a.root, a.subject, f"s{a.session}")
    ok, fr = cam.read()
    meta = {"subject": a.subject, "session": a.session, "other": a.other, "level": a.level, "device": a.device,
            "glasses": a.glasses, "date": time.strftime("%Y-%m-%d"), "software": git_rev(),
            "frame_size": [int(fr.shape[1]), int(fr.shape[0])] if ok else None, "embedding_hz": EMB_HZ}
    done = []
    i = 0
    try:
        while i < len(names):
            task = TASKS[names[i]]
            if a.time_scale != 1.0:
                task = Task(task.name, task.seconds * a.time_scale, task.instruction, task.kind, task.stimulus)
            head = f"Volunteer {a.subject}, session {a.session}: task {i + 1} of {len(names)}"
            go = rec.wait_start(task, head)
            if go == "quit":
                break
            if go == "skip":
                i += 1
                continue
            video = os.path.join(folder, f"{task.name}.mp4") if a.level == "video" else None
            if video:
                os.makedirs(folder, exist_ok=True)
            status, data = rec.record(task, video, seed=zlib.crc32(f"{a.subject}/{a.session}/{task.name}".encode()))
            if status == "quit":
                break
            if status == "redo":
                continue
            if not len(data["t"]):
                print(f"{task.name}: no frames from the camera, not saved", flush=True)
                if a.auto:
                    break
                continue
            m = save(folder, task, data, meta)
            done.append(m)
            print(f"{task.name}: {m['frames']} frames at {m['fps']} fps, face found {100 * m['face_rate']:.0f}%, "
                  f"{m['embeddings']} embeddings", flush=True)
            i += 1
    finally:
        cam.release()
        if show:
            cv2.destroyAllWindows()
    print(f"Saved {len(done)} task(s) in {folder}")
    return done


if __name__ == "__main__":
    main()
