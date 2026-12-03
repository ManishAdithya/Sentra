"""Tray icon (pystray) + privacy shield (tkinter). tkinter owns the main thread; the engine
posts events into a queue that the Tk loop drains."""
import queue
import time
import tkinter as tk

from PIL import Image, ImageDraw

from . import winapi

COLORS = {
    "owner": (46, 160, 67), "checking": (210, 153, 34), "away": (210, 153, 34),
    "stranger": (200, 40, 40), "locked": (120, 120, 120), "paused": (120, 120, 120),
}
LABELS = {
    "owner": "You are at the screen", "checking": "Checking who is there", "away": "Nobody at the screen",
    "stranger": "Someone else is at the screen", "locked": "Locked", "paused": "Paused",
}


def _icon_image(state):
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = COLORS.get(state, (120, 120, 120))
    d.ellipse((2, 14, 62, 50), fill=(255, 255, 255, 255), outline=c, width=5)   # eye
    d.ellipse((22, 18, 42, 46), fill=c)                                          # iris
    d.ellipse((28, 26, 36, 38), fill=(20, 20, 20))                               # pupil
    return img


class SentraUI:
    def __init__(self, root, cfg, user):
        self.root, self.cfg, self.user = root, cfg, user
        self.engine = None                    # attached with attach() once it exists
        self.events = queue.Queue()
        self.state, self.score = "checking", None
        self.shield_win = None
        self.snooze_until = 0.0
        self.icon = self._make_icon()

    def attach(self, engine):
        self.engine = engine

    # engine -> UI (any thread)
    def post(self, kind, payload):
        self.events.put((kind, payload))

    def run(self, debug=False):
        self.debug = debug
        self.icon.run_detached()
        self.engine.start()
        self.root.after(100, self._pump)
        try:
            self.root.mainloop()
        finally:
            self.engine.stop()
            self.icon.stop()

    # ---------- tray ----------
    def _make_icon(self):
        import pystray
        M = pystray.MenuItem
        menu = pystray.Menu(
            M(lambda _: f"Sentra - {self.user}", None, enabled=False),
            M(lambda _: self._status_text(), None, enabled=False),
            pystray.Menu.SEPARATOR,
            M("Lock now", lambda: self.engine.lock_now()),
            M("Pause 15 minutes", lambda: self.engine.pause(15 * 60)),
            M("Pause 1 hour", lambda: self.engine.pause(60 * 60)),
            M("Resume", lambda: self.engine.resume(), visible=lambda _: self.state == "paused"),
            pystray.Menu.SEPARATOR,
            M("Quit", lambda: self.root.after(0, self.root.quit)),
        )
        return pystray.Icon("sentra", _icon_image("checking"), "Sentra", menu)

    def _status_text(self):
        s = LABELS.get(self.state, self.state)
        if self.score is not None and self.state not in ("locked", "paused"):
            s += f" (match {self.score:.2f})"
        if self.cfg.dry_run:
            s += " [dry run]"
        return s

    # ---------- event pump (Tk thread) ----------
    def _pump(self):
        try:
            while True:
                kind, p = self.events.get_nowait()
                if kind == "state":
                    if p["state"] != self.state:
                        self.state = p["state"]
                        self.icon.icon = _icon_image(self.state)
                    self.score = p["score"]
                    self.icon.title = "Sentra: " + self._status_text()
                    self.icon.update_menu()
                elif kind == "shield_on":
                    self._shield(True)
                elif kind == "shield_off":
                    self._shield(False)
                elif kind in ("notice", "error", "locked"):
                    msg = p if kind != "locked" else f"Locked ({p})"
                    print(time.strftime("%H:%M:%S"), msg)
                    if kind != "locked" and self.icon.HAS_NOTIFICATION:
                        self.icon.notify(msg, "Sentra")
        except queue.Empty:
            pass
        if self.snooze_until and time.time() >= self.snooze_until:
            self.snooze_until = 0.0
            if self.engine.monitor.shield:      # onlooker still there after the snooze
                self._shield(True)
        if self.debug and self.engine.debug_frame is not None:
            import cv2
            cv2.imshow("Sentra debug", self.engine.debug_frame)
            cv2.waitKey(1)
        self.root.after(100, self._pump)

    # ---------- privacy shield ----------
    def _shield(self, on):
        if on and time.time() < self.snooze_until:
            return
        if on and self.shield_win is None:
            w = tk.Toplevel(self.root)
            w.overrideredirect(True)
            w.attributes("-topmost", True)
            w.attributes("-alpha", 0.96)
            vs = winapi.virtual_screen()
            if vs:
                x, y, cw, ch = vs
            else:
                x, y, cw, ch = 0, 0, w.winfo_screenwidth(), w.winfo_screenheight()
            w.geometry(f"{cw}x{ch}+{x}+{y}")
            w.configure(bg="#111")
            tk.Label(w, text="Someone behind you is looking at the screen",
                     fg="white", bg="#111", font=("Segoe UI", 28)).place(relx=0.5, rely=0.45, anchor="center")
            tk.Label(w, text=f"The screen comes back when they leave. Click to hide this for "
                             f"{int(self.cfg.shield_snooze_s)} s.",
                     fg="#aaa", bg="#111", font=("Segoe UI", 14)).place(relx=0.5, rely=0.53, anchor="center")
            w.bind("<Button-1>", lambda e: self._snooze())
            self.shield_win = w
        elif not on and self.shield_win is not None:
            self.shield_win.destroy()
            self.shield_win = None

    def _snooze(self):
        self.snooze_until = time.time() + self.cfg.shield_snooze_s
        self._shield(False)
