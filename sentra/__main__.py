"""Sentra: identity-aware screen guard.

    python -m sentra --user <name>            arm and start guarding (Windows)
    python -m sentra --user <name> --dry-run  log decisions instead of locking (for tuning)
    python -m sentra --user <name> --debug    also show the camera with faces and the match score

Enrol first with the web console (python server.py).
"""
import argparse
import sys
import tkinter as tk
from tkinter import messagebox, simpledialog

from .config import DEFAULT_PATH, Config


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sentra", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--user", help="enrolled username (asked for if omitted)")
    ap.add_argument("--camera", type=int)
    ap.add_argument("--config", default=DEFAULT_PATH, help="JSON file overriding defaults in sentra/config.py")
    ap.add_argument("--dry-run", action="store_true", default=None, help="never lock, only log what would happen")
    ap.add_argument("--debug", action="store_true", help="show the camera view with faces and score")
    args = ap.parse_args(argv)
    cfg = Config.load(args.config, camera=args.camera, dry_run=args.dry_run)

    root = tk.Tk()
    root.withdraw()
    user = args.user or simpledialog.askstring("Sentra", "Username:", parent=root)
    if not user:
        return 1

    print("Loading models ...")
    from periocular.system import PeriocularAuth
    from .arming import arm
    from .engine import Engine
    from .scorer import OwnerScorer
    from .ui import SentraUI
    auth = PeriocularAuth()

    for attempt in range(3):
        pin = simpledialog.askstring("Sentra", f"PIN for {user}:", show="*", parent=root)
        if not pin:
            return 1
        res = arm(auth, user, pin, camera=cfg.camera)
        if res.get("ok"):
            break
        reason, score = str(res.get("reason")), res.get("score")
        if "not enrolled" in reason:
            messagebox.showerror("Sentra", f"{reason}\n\nEnrolled users: {', '.join(sorted(auth.store.db))}", parent=root)
            return 1
        if reason == "liveness failed":
            hint = f"Blink exactly the number of times shown (you blinked {res.get('blinks')}, asked {res.get('required')})."
        elif score is not None and score < 0.58:
            hint = (f"Match {score:.2f} is what an unrelated person scores (~0.50). Usually the PIN is not the one "
                    f"used at enrolment, or this is a different person's account.")
        elif score is not None:
            hint = f"Match {score:.2f} is close to the threshold {auth.threshold:.2f}: face the camera in good light."
        else:
            hint = ""
        print(f"Arming failed: {reason} (score={score})")
        messagebox.showwarning("Sentra", f"Could not confirm it's you: {reason}\n\n{hint}", parent=root)
    else:
        return 1

    dim = sum(p.W.shape[1] for p in auth.emb.proj.values())
    scorer = OwnerScorer.from_store(auth.store, user, pin, dim, window=cfg.window, min_window=cfg.min_window)
    del pin                                         # only the derived projection is kept
    auth.store.log(event="sentra_armed", user=user, score=round(res.get("score") or 0, 4), dry_run=cfg.dry_run)
    print(f"Armed for {user} (match {res.get('score') or 0:.3f}). Sentra is in the system tray.")

    ui = SentraUI(root, cfg, user)
    ui.attach(Engine(cfg, auth, scorer, user, ui.post))
    ui.run(debug=args.debug)
    auth.store.log(event="sentra_stopped", user=user)
    return 0


if __name__ == "__main__":
    sys.exit(main())
