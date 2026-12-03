"""Live periocular authentication demo (webcam).

Keys:  E enrol   V verify   R revoke   P toggle periocular view   Q quit
Text entry (username / PIN) happens on screen: type, Backspace to delete, Enter to confirm, Esc to cancel.
"""
import argparse
import time

import cv2
import numpy as np

from periocular.detect import Landmarker, R_EYE, L_EYE, eye_aspect_ratio, eye_centers, periocular_crop
from periocular.liveness import BlinkChallenge, BlinkCounter
from periocular.system import PeriocularAuth

GREEN, RED, AMBER, WHITE, GREY, BLUE = (80, 200, 80), (60, 60, 230), (0, 190, 255), (255, 255, 255), (150, 150, 150), (230, 160, 40)
FONT = cv2.FONT_HERSHEY_SIMPLEX


def text(img, s, org, scale=0.6, color=WHITE, thick=1, box=True):
    """Text on a dark label box (readable on any background)."""
    (w, h), base = cv2.getTextSize(s, FONT, scale, thick)
    x, y = org
    if box:
        x0, y0, x1, y1 = max(x - 4, 0), max(y - h - 5, 0), min(x + w + 4, img.shape[1]), min(y + base + 3, img.shape[0])
        roi = img[y0:y1, x0:x1]
        img[y0:y1, x0:x1] = (roi * 0.35).astype(np.uint8)
    cv2.putText(img, s, org, FONT, scale, color, thick, cv2.LINE_AA)


class App:
    ENROL_FRAMES, VERIFY_FRAMES, MIN_IOD = 20, 10, 55

    def __init__(self, cam):
        print("Loading models ...")
        self.auth = PeriocularAuth()
        self.lm = Landmarker(video=True)
        self.cap = cv2.VideoCapture(cam)
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        self.state, self.inputs, self.prompts, self.buf = "idle", [], [], ""
        self.msg, self.msg_col, self.msg_until = "Press E to enrol, V to verify", WHITE, 0
        self.show_peri, self.result = True, None
        self.ear_hist, self.blinks = [], BlinkCounter()
        self.t0 = time.time()

    # ---------- on-screen text input ----------
    def ask(self, prompts, then):
        self.state, self.prompts, self.inputs, self.buf, self.after_input = "input", prompts, [], "", then

    def key_input(self, k):
        if k == 27:
            self.state = "idle"; self.say("Cancelled", GREY)
        elif k in (13, 10):
            if self.buf:
                self.inputs.append(self.buf); self.buf = ""
                if len(self.inputs) == len(self.prompts):
                    self.state = "idle"; self.after_input(*self.inputs)
        elif k in (8, 127):
            self.buf = self.buf[:-1]
        elif 32 <= k < 127 and len(self.buf) < 24:
            self.buf += chr(k)

    def say(self, s, col=WHITE, secs=4):
        self.msg, self.msg_col, self.msg_until = s, col, time.time() + secs

    # ---------- actions ----------
    def check_enrol_user(self, user):
        if self.auth.exists(user):
            self.state = "idle"
            self.auth.store.log(event="enrol_refused", user=user, reason="username already enrolled")
            return self.say(f"'{user}' is already enrolled. To replace it, press R and verify as '{user}' first.", RED, 6)
        self.ask(["PIN (secret key)"], lambda pin: self.start_enrol(user, pin))

    def start_enrol(self, user, pin):
        if len(pin) < 4:
            return self.say("PIN must be at least 4 characters", RED)
        self.user, self.pin, self.frames, self.state = user, pin, [], "enrol"
        self.say(f"Enrolling '{user}': look at the camera, eyes open. Turn slightly left/right.", AMBER, 30)

    def start_verify(self, user, pin, purpose="login"):
        if not self.auth.exists(user):
            return self.say(f"User '{user}' is not enrolled", RED)
        self.user, self.pin, self.frames, self.state = user, pin, [], "verify"
        self.purpose = purpose
        self.challenge = BlinkChallenge(window_s=5.0)
        what = "to REVOKE - " if purpose == "revoke" else ""
        self.say(f"Verify {what}liveness: BLINK {self.challenge.required} TIME(S) within 5 s", AMBER, 30)

    # ---------- main loop ----------
    def run(self):
        while True:
            ok, frame = self.cap.read()
            if not ok:
                print("Camera read failed"); break
            frame = cv2.flip(frame, 1)
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            now = time.time()
            pts = self.lm(frame, int((now - self.t0) * 1000))
            vis = frame.copy()
            crop = None
            if pts is not None:
                e = float(eye_aspect_ratio(pts))
                self.ear_hist = (self.ear_hist + [e])[-150:]
                self.blinks.update(e)
                r, l = eye_centers(pts)
                iod = float(np.linalg.norm(l - r))
                crop = periocular_crop(gray, pts)
                base = self.blinks.open_ear
                eyes_open = base is None or e > 0.8 * base
                good = iod >= self.MIN_IOD and eyes_open
                self.draw_face(vis, pts, iod, good)
                self.step(crop, good, e, now)
            elif self.state in ("enrol", "verify"):
                self.say("No face detected", RED, 1)
            self.draw_ui(vis, crop)
            cv2.imshow("Periocular Authentication", vis)
            k = cv2.waitKey(1) & 0xFF
            if k == 255:
                continue
            if self.state == "input":
                self.key_input(k)
            elif k in (ord("q"), ord("Q")):
                break
            elif k in (ord("e"), ord("E")) and self.state == "idle":
                self.ask(["Username"], self.check_enrol_user)
            elif k in (ord("v"), ord("V")) and self.state == "idle":
                self.ask(["Username", "PIN"], self.start_verify)
            elif k in (ord("r"), ord("R")) and self.state == "idle":
                self.ask(["Username to revoke", "PIN"], lambda u, p: self.start_verify(u, p, "revoke"))
            elif k in (ord("p"), ord("P")):
                self.show_peri = not self.show_peri
        self.cap.release(); cv2.destroyAllWindows(); self.lm.close()

    def step(self, crop, good, ear, now):
        if self.state == "enrol":
            if good and (not self.frames or now - self.last_cap > 0.12):
                self.frames.append(crop); self.last_cap = now
            if len(self.frames) >= self.ENROL_FRAMES:
                emb = self.auth.emb(self.frames)
                self.state = "idle"
                try:
                    v = self.auth.enrol(self.user, self.pin, emb)
                except PermissionError as e:
                    return self.say(str(e), RED, 6)
                self.say(f"Enrolled '{self.user}' (template v{v}, {len(self.frames)} frames). Only a 1024-bit BioHash is stored.", GREEN, 6)
        elif self.state == "verify":
            st = self.challenge.update(ear, now)
            if good and len(self.frames) < self.VERIFY_FRAMES and (not self.frames or now - self.last_cap > 0.15):
                self.frames.append(crop); self.last_cap = now
            if st != "running":
                live = st == "pass"
                if len(self.frames) < 3:
                    self.state = "idle"; return self.say("Not enough good frames - try again", RED)
                emb = self.auth.emb(self.frames)
                if self.purpose == "revoke":
                    res = self.auth.revoke(self.user, self.pin, emb, live=live)
                else:
                    res = self.auth.verify(self.user, self.pin, emb, live=live)
                self.result = (res, now + 6, self.challenge.counter.blinks, self.challenge.required)
                self.state = "idle"
                if self.purpose == "revoke":
                    if res["revoked"]:
                        self.say(f"Verified. Template for '{self.user}' revoked - press E to enrol a new one.", GREEN, 6)
                    else:
                        self.say(f"REVOKE DENIED  -  {res['reason']}", RED, 6)
                elif res["accepted"]:
                    self.say(f"ACCESS GRANTED  -  welcome {self.user}", GREEN, 6)
                else:
                    self.say(f"ACCESS DENIED  -  {res['reason']}", RED, 6)

    # ---------- drawing ----------
    def draw_face(self, vis, pts, iod, good):
        for idx in (R_EYE, L_EYE):
            cv2.polylines(vis, [pts[idx].astype(np.int32)], True, GREEN if good else AMBER, 1, cv2.LINE_AA)
        r, l = eye_centers(pts)
        c = (r + l) / 2
        w, h = 1.1 * iod, 0.46 * iod
        ang = np.degrees(np.arctan2(l[1] - r[1], l[0] - r[0]))
        box = cv2.boxPoints(((float(c[0]), float(c[1] - 0.1 * iod)), (2 * w, 2 * h), ang)).astype(np.int32)
        cv2.polylines(vis, [box], True, GREEN if good else AMBER, 2, cv2.LINE_AA)
        if iod < self.MIN_IOD:
            text(vis, "Move closer", (int(c[0]) - 60, int(c[1] - h - 30)), 0.6, AMBER)

    def draw_ui(self, vis, crop):
        H, W = vis.shape[:2]
        cv2.rectangle(vis, (0, 0), (W, 44), (25, 25, 25), -1)
        text(vis, "Periocular Biometric Authentication", (12, 29), 0.7, WHITE, 2, box=False)
        s = f"users enrolled: {len(self.auth.store.db)}   threshold: {self.auth.threshold:.3f}"
        text(vis, s, (W - cv2.getTextSize(s, FONT, 0.5, 1)[0][0] - 16, 29), 0.5, GREY, box=False)
        if self.show_peri and crop is not None:
            pc = cv2.cvtColor(cv2.resize(crop, (288, 120)), cv2.COLOR_GRAY2BGR)
            vis[56:176, W - 300:W - 12] = pc
            cv2.rectangle(vis, (W - 300, 56), (W - 12, 176), WHITE, 1)
            text(vis, "aligned periocular input", (W - 300, 194), 0.45, GREY)
        if len(self.ear_hist) > 2:
            x0, y0, gw, gh = 12, H - 110, 300, 70
            cv2.rectangle(vis, (x0, y0), (x0 + gw, y0 + gh), (30, 30, 30), -1)
            e = np.array(self.ear_hist)
            xs = np.linspace(x0, x0 + gw, len(e)).astype(int)
            ys = (y0 + gh - np.clip(e / 0.45, 0, 1) * gh).astype(int)
            cv2.polylines(vis, [np.stack([xs, ys], 1)], False, BLUE, 2, cv2.LINE_AA)
            text(vis, f"eye aspect ratio   blinks seen: {self.blinks.blinks}", (x0, y0 - 10), 0.45, WHITE)
        if self.state == "enrol":
            self.bar(vis, len(self.frames) / self.ENROL_FRAMES, "capturing enrolment frames")
        if self.state == "verify":
            c = self.challenge
            left = max(0.0, c.window_s - (time.time() - (c.t0 or time.time())))
            text(vis, f"BLINK {c.required}x   seen: {c.counter.blinks}   {left:.1f}s", (W // 2 - 170, 90), 1.0, AMBER, 2)
        if self.result and time.time() < self.result[1]:
            res, _, nb, req = self.result
            col = GREEN if res["accepted"] else RED
            x0, y0 = W // 2 - 220, H - 170
            cv2.rectangle(vis, (x0, y0), (x0 + 440, y0 + 70), (25, 25, 25), -1)
            s = res["score"]; tx = x0 + 20 + int(400 * np.clip((res["threshold"] - 0.4) / 0.6, 0, 1))
            cv2.rectangle(vis, (x0 + 20, y0 + 40), (x0 + 20 + int(400 * np.clip((s - 0.4) / 0.6, 0, 1)), y0 + 56), col, -1)
            cv2.line(vis, (tx, y0 + 34), (tx, y0 + 62), WHITE, 2)
            text(vis, f"match score {s:.3f} (threshold {res['threshold']:.3f})   liveness: {nb}/{req} blinks",
                 (x0 + 10, y0 + 24), 0.5, WHITE, box=False)
        if self.state == "input":
            x0, y0 = W // 2 - 230, H // 2 - 60
            cv2.rectangle(vis, (x0, y0), (x0 + 460, y0 + 110), (30, 30, 30), -1)
            cv2.rectangle(vis, (x0, y0), (x0 + 460, y0 + 110), WHITE, 1)
            p = self.prompts[len(self.inputs)]
            shown = "*" * len(self.buf) if "PIN" in p else self.buf
            text(vis, p + ":", (x0 + 16, y0 + 36), 0.7, AMBER, box=False)
            text(vis, shown + "_", (x0 + 16, y0 + 78), 0.9, WHITE, 2, box=False)
        elif time.time() < self.msg_until or self.state == "idle":
            m = self.msg if time.time() < self.msg_until else "E enrol   V verify   R revoke   P periocular view   Q quit"
            col = self.msg_col if time.time() < self.msg_until else GREY
            text(vis, m, (12, 72), 0.6, col, 1 + (col in (GREEN, RED)))

    def bar(self, vis, frac, label):
        H, W = vis.shape[:2]
        x0, y0 = W // 2 - 200, H - 60
        cv2.rectangle(vis, (x0, y0), (x0 + 400, y0 + 18), (40, 40, 40), -1)
        cv2.rectangle(vis, (x0, y0), (x0 + int(400 * min(frac, 1)), y0 + 18), GREEN, -1)
        text(vis, label, (x0, y0 - 8), 0.5, WHITE)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--camera", type=int, default=0)
    App(ap.parse_args().camera).run()
