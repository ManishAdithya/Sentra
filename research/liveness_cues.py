"""Webcam liveness cues computed from the volunteer recordings (no images needed).

  * pulse   remote photoplethysmography: the POS method (Wang et al., 2017) on the mean colour of
            three skin patches (forehead, both cheeks). Score = SNR of the strongest heart-rate peak
            (0.7-3 Hz) in dB, plus how well the patches agree on the rate. Skin pulses; a photo does
            not, and a phone screen re-filmed by a webcam mostly loses it.
  * depth   a photo or a phone screen is flat, so its landmarks move like a plane: frame to frame
            they fit one homography almost exactly. A real head turning a little shows parallax
            (nose against cheeks). Score = landmark residual after the best homography, in IOD.
  * blinks  blinks per minute.
  * gaze    challenge-response: the screen moves a dot on a path the attacker can't know in advance;
            a live person's eyes follow it. Score = correlation between the dot and the measured gaze
            (best lag up to 0.5 s; the image is mirrored, so horizontal correlation is negative).
            Only measured while the dot is shown.

    python -m research.liveness_cues [--root data/volunteers] [--window 10]
"""
import argparse
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from research import metrics as M  # noqa: E402
from research.eval_volunteers import blinks, load  # noqa: E402

FS = 30.0                      # resampling rate for the colour signals
BAND = (0.7, 3.0)              # 42-180 beats per minute
# stable, well-spread landmarks for the planarity test: eye corners, brows, nose tip and bridge,
# cheekbones, mouth corners, chin, face sides (depth differs between them on a real head)
RIGID = [33, 133, 362, 263, 70, 300, 1, 4, 168, 6, 197, 50, 280, 61, 291, 152, 234, 454, 10, 199]


# ---------------------------------------------------------------- pulse
def resample(t, x, fs=FS):
    """Uniformly resample x(t) (rows = time) at fs, interpolating over NaNs."""
    tt = np.arange(t[0], t[-1], 1 / fs)
    x = np.asarray(x, float).reshape(len(t), -1)
    out = np.empty((len(tt), x.shape[1]))
    for j in range(x.shape[1]):
        ok = np.isfinite(x[:, j])
        out[:, j] = np.interp(tt, t[ok], x[ok, j]) if ok.sum() >= 2 else np.nan
    return tt, out


def pos(rgb, fs=FS, win_s=1.6):
    """Plane-Orthogonal-to-Skin pulse signal from an (n, 3) RGB trace (Wang et al., 2017)."""
    n, L = len(rgb), int(win_s * fs)
    h = np.zeros(n)
    P = np.array([[0, 1, -1], [-2, 1, 1]], float)
    for s in range(0, n - L + 1):
        c = rgb[s:s + L]
        cn = c / (c.mean(0) + 1e-9)
        S = cn @ P.T
        p = S[:, 0] + (S[:, 0].std() / (S[:, 1].std() + 1e-9)) * S[:, 1]
        h[s:s + L] += p - p.mean()
    return h


def spectrum(x, fs=FS):
    x = (x - x.mean()) * np.hanning(len(x))
    n = max(len(x), int(fs * 60))              # zero-pad to 1 bpm resolution
    f = np.fft.rfftfreq(n, 1 / fs)
    return f, np.abs(np.fft.rfft(x, n)) ** 2


def pulse_snr(h, fs=FS):
    """(SNR in dB, heart rate in bpm): power within 0.1 Hz of the peak and its first harmonic,
    against the rest of the 0.7-3 Hz band (de Haan & Jeanne, 2013)."""
    f, p = spectrum(h, fs)
    band = (f >= BAND[0]) & (f <= BAND[1])
    if not band.any() or p[band].sum() <= 0:
        return np.nan, np.nan
    f0 = f[band][np.argmax(p[band])]
    sig = band & ((np.abs(f - f0) <= 0.1) | (np.abs(f - 2 * f0) <= 0.2))
    noise = band & ~sig
    return float(10 * np.log10(p[sig].sum() / (p[noise].sum() + 1e-12))), float(60 * f0)


def pulse_cue(t, rgb3):
    """rgb3: (n, 3 patches, 3 colours). Returns SNR of the best patch, the rate, and the spread
    of the rates found in the three patches (bpm; small = they agree)."""
    snrs, rates = [], []
    for k in range(rgb3.shape[1]):
        tt, x = resample(t, rgb3[:, k])
        if not np.all(np.isfinite(x)) or len(tt) < FS * 4:
            continue
        s, r = pulse_snr(pos(x))
        snrs.append(s)
        rates.append(r)
    if not snrs:
        return {"pulse_snr": np.nan, "pulse_bpm": np.nan, "pulse_spread": np.nan}
    b = int(np.nanargmax(snrs))
    return {"pulse_snr": snrs[b], "pulse_bpm": rates[b], "pulse_spread": float(np.ptp(rates)) if len(rates) > 1 else np.nan}


# ---------------------------------------------------------------- depth (planarity)
def planarity(landmarks, iod, step=8, min_move=0.02):
    """Median residual (in IOD) of a homography fitted between frames `step` apart, over the pairs
    where the face actually moved (mean landmark shift >= min_move IOD). None if it never moved:
    a still head can't show parallax, so it is no evidence either way."""
    res = []
    for i in range(0, len(landmarks) - step, max(step // 2, 1)):
        a, b = landmarks[i, RIGID].astype(np.float32), landmarks[i + step, RIGID].astype(np.float32)
        d = iod[i]
        if not (np.isfinite(a).all() and np.isfinite(b).all() and np.isfinite(d) and d > 0):
            continue
        if np.linalg.norm(b - a, axis=1).mean() / d < min_move:
            continue
        H, _ = cv2.findHomography(a, b, 0)
        if H is None:
            continue
        pa = cv2.perspectiveTransform(a[None], H)[0]
        res.append(float(np.linalg.norm(pa - b, axis=1).mean() / d))
    return (float(np.median(res)), len(res)) if res else (np.nan, 0)


# ---------------------------------------------------------------- gaze following
def gaze_follow(gz, stim, max_lag=15):
    """Mean of (-corr_x, corr_y) between dot and gaze at the best lag (0..max_lag frames).
    NaN when the dot was not shown for most of the window."""
    ok = np.isfinite(gz).all(1) & np.isfinite(stim).all(1)
    if ok.mean() < 0.8 or ok.sum() < 30:
        return np.nan
    g, s = gz[ok], stim[ok]
    best = -np.inf
    for lag in range(0, max_lag + 1):
        a, b = (g[lag:], s[:len(s) - lag]) if lag else (g, s)
        if np.std(b[:, 0]) < 1e-6 or np.std(b[:, 1]) < 1e-6 or np.std(a[:, 0]) < 1e-9 or np.std(a[:, 1]) < 1e-9:
            continue
        cx, cy = np.corrcoef(a[:, 0], b[:, 0])[0, 1], np.corrcoef(a[:, 1], b[:, 1])[0, 1]
        best = max(best, (-cx + cy) / 2)
    return float(best) if np.isfinite(best) else np.nan


# ---------------------------------------------------------------- blinks
def blink_cue(d, t0, t1):
    sel = (d["t"] >= t0) & (d["t"] < t1)
    b = blinks({"t": d["t"][sel], "ear": d["ear"][sel]})
    return {"blinks_per_min": 60 * len(b) / max(t1 - t0, 1e-6)}


# ---------------------------------------------------------------- per window
def window_cues(rec, win_s=10.0, step_s=5.0):
    d = rec["data"]
    t = d["t"]
    out = []
    if len(t) < 2:
        return out
    for t0 in np.arange(t[0], t[-1] - win_s + 1e-9, step_s):
        sel = (t >= t0) & (t < t0 + win_s) & d["face"]
        if sel.sum() < 0.8 * win_s * 15:                       # need a mostly visible face
            continue
        c = {"task": rec["task"], "kind": rec["kind"], "subject": rec["subject"], "t0": float(t0)}
        c.update(pulse_cue(t[sel], d["rgb"][sel]))
        c["planarity"], c["planarity_pairs"] = planarity(d["landmarks"][sel].astype(np.float32), d["iod"][sel])
        c.update(blink_cue(d, t0, t0 + win_s))
        c["gaze_follow"] = gaze_follow(d["gaze"][sel], d["stim"][sel])
        out.append(c)
    return out


CUES = {                       # name: (feature, higher means live?)
    "pulse SNR": ("pulse_snr", True),
    "depth (non-planarity)": ("planarity", True),
    "blink rate": ("blinks_per_min", True),
    "gaze following": ("gaze_follow", True),
}
SKIP = {"enrol_glasses", "leave", "glance"}                     # tasks that are not "sitting at the screen"


def evaluate(rows, bpcer_target=0.05):
    """Per cue: the threshold that keeps BPCER at the target on genuine windows, and the APCER
    per attack there. Fused: a window is live if a majority of the available cues say so."""
    gen = [r for r in rows if r["kind"] == "genuine" and r["task"] not in SKIP]
    att = [r for r in rows if r["kind"] == "attack"]
    out, thr = {}, {}
    for name, (key, up) in CUES.items():
        g = np.array([r[key] for r in gen], float)
        g = g[np.isfinite(g)]
        if len(g) < 3:
            continue
        sign = 1 if up else -1
        thr[key] = sign * np.quantile(sign * g, bpcer_target)
        attacks = {}
        for a in sorted({r["task"] for r in att}):
            v = np.array([r[key] for r in att if r["task"] == a], float)
            v = v[np.isfinite(v)]
            attacks[a] = list(v)
        measured = {k: v for k, v in attacks.items() if len(v)}    # attacks recorded without this cue drop out
        if not measured:
            rep = {}
        elif up:
            rep = M.pad_report(list(g), measured, threshold=thr[key])
        else:
            rep = M.pad_report(list(-g), {k: list(-np.array(v)) for k, v in measured.items()}, threshold=-thr[key])
        out[name] = {**rep, "threshold": float(thr[key]), "genuine_median": float(np.median(g)),
                     "attack_median": {a: (float(np.median(v)) if len(v) else None) for a, v in attacks.items()},
                     "APCER_per_attack": {a: float(np.mean(np.array(v) >= thr[key])) if len(v) else None
                                          for a, v in attacks.items()}}

    def live(r):
        """At least half of the cues that could be measured in this window say 'live'."""
        votes = [r[k] >= thr[k] for k in thr if np.isfinite(r[k])]
        return bool(votes) and 2 * sum(votes) >= len(votes)

    fused = {"BPCER": float(np.mean([not live(r) for r in gen])) if gen else None,
             "APCER": {a: float(np.mean([live(r) for r in att if r["task"] == a]))
                       for a in sorted({r["task"] for r in att})}}

    # Sentra's design: the two challenge cues must BOTH pass (blinks rule out photos, following the
    # dot rules out replays); judged on windows where the dot was shown
    def challenge(r):
        return all(k in thr and np.isfinite(r[k]) and r[k] >= thr[k] for k in ("blinks_per_min", "gaze_follow"))

    gd = [r for r in gen if np.isfinite(r["gaze_follow"])]
    ad = [r for r in att if np.isfinite(r["gaze_follow"])]
    if gd and ad:
        fused["challenge"] = {"genuine_windows": len(gd), "BPCER": float(np.mean([not challenge(r) for r in gd])),
                              "APCER": {a: float(np.mean([challenge(r) for r in ad if r["task"] == a]))
                                        for a in sorted({r["task"] for r in ad})}}
        g_ok = lambda r: r["gaze_follow"] >= thr["gaze_follow"]  # noqa: E731
        fused["gaze_only"] = {"genuine_windows": len(gd), "BPCER": float(np.mean([not g_ok(r) for r in gd])),
                              "APCER": {a: float(np.mean([g_ok(r) for r in ad if r["task"] == a]))
                                        for a in sorted({r["task"] for r in ad})},
                              "blinks_per_min_during_dot": float(np.median([r["blinks_per_min"] for r in gd]))}
    return out, fused


def report(rows, per_cue, fused, win_s):
    n_g = sum(r["kind"] == "genuine" and r["task"] not in SKIP for r in rows)
    n_a = sum(r["kind"] == "attack" for r in rows)
    L = ["# Liveness cues", "",
         f"{win_s:.0f}-second windows: {n_g} genuine, {n_a} attack. Each cue's threshold keeps 5% of genuine "
         "windows rejected (BPCER 5%); APCER = share of attack windows accepted as live (ISO/IEC 30107-3).", "",
         "| Cue | Genuine median | Threshold | " + " | ".join(f"{a} median | APCER {a}" for a in fused["APCER"]) +
         " |", "|---|---|---|" + "---|---|" * len(fused["APCER"])]
    for name, c in per_cue.items():
        cells = []
        for a in fused["APCER"]:
            m = c["attack_median"].get(a)
            ap = c.get("APCER_per_attack", {}).get(a)
            cells += ["" if m is None else f"{m:.2f}", "" if ap is None else f"{100 * ap:.0f}%"]
        L.append(f"| {name} | {c['genuine_median']:.2f} | {c['threshold']:.2f} | " + " | ".join(cells) + " |")
    L += ["", f"Majority vote of all cues: BPCER {100 * (fused['BPCER'] or 0):.0f}%, " +
          ", ".join(f"APCER {a} {100 * v:.0f}%" for a, v in fused["APCER"].items()) + "."]
    ch = fused.get("challenge")
    if ch:
        L += ["", f"Blink check AND gaze challenge (windows with the dot, {ch['genuine_windows']} genuine): "
              f"BPCER {100 * ch['BPCER']:.0f}%, " +
              ", ".join(f"APCER {a} {100 * v:.0f}%" for a, v in ch["APCER"].items()) + "."]
    go = fused.get("gaze_only")
    if go:
        L += ["", f"Gaze challenge alone: BPCER {100 * go['BPCER']:.0f}%, " +
              ", ".join(f"APCER {a} {100 * v:.0f}%" for a, v in go["APCER"].items()) +
              f". People blink less while following the dot (median {go['blinks_per_min_during_dot']:.0f} / min), "
              "so a blink-rate rule should not run during the gaze challenge; ask for blinks separately."]
    by_task = {}
    for r in rows:
        by_task.setdefault(r["task"], []).append(r)
    L += ["", "## Per task (medians)", "", "| Task | Kind | Windows | Pulse SNR (dB) | Pulse rate (bpm) | "
          "Rate spread (bpm) | Non-planarity (IOD) | Blinks / min | Gaze following |",
          "|---|---|---|---|---|---|---|---|---|"]
    def med(rs, k, fmt):
        v = [r[k] for r in rs if np.isfinite(r[k])]
        return format(float(np.median(v)), fmt) if v else ""
    for task, rs in sorted(by_task.items(), key=lambda x: (x[1][0]["kind"], x[0])):
        L.append(f"| {task} | {rs[0]['kind']} | {len(rs)} | {med(rs, 'pulse_snr', '.1f')} | "
                 f"{med(rs, 'pulse_bpm', '.0f')} | {med(rs, 'pulse_spread', '.0f')} | {med(rs, 'planarity', '.4f')} | "
                 f"{med(rs, 'blinks_per_min', '.0f')} | {med(rs, 'gaze_follow', '.2f')} |")
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.join("data", "volunteers"))
    ap.add_argument("--out", default=os.path.join("results", "research"))
    ap.add_argument("--window", type=float, default=10.0)
    a = ap.parse_args(argv)
    rows = [c for r in load(a.root) for c in window_cues(r, a.window, a.window / 2)]
    if not rows:
        sys.exit(f"No usable recordings in {a.root}")
    per_cue, fused = evaluate(rows)
    os.makedirs(a.out, exist_ok=True)
    json.dump({"windows": rows, "cues": per_cue, "fused": fused}, open(os.path.join(a.out, "liveness.json"), "w"),
              indent=2, default=float)
    md = report(rows, per_cue, fused, a.window)
    open(os.path.join(a.out, "liveness.md"), "w", encoding="utf-8").write(md)
    print(md)


if __name__ == "__main__":
    main()
