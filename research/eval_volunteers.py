"""Analyse the volunteer recordings (research/PROTOCOL.md) the way Sentra would score them.

    python -m research.eval_volunteers [--root data/volunteers] [--out results/research]

Scoring mirrors the deployed app:
  * an embedding is only used if Sentra would score that frame: eye-region quality OK, eyes
    open, head pose and gaze within the configured deviation from the person's enrolment pose;
  * a decision = the mean of `window` (6) consecutive usable embeddings no more than 3 s apart;
  * the score = BioHash similarity (1024 bits) to the template built from the enrol task,
    under that person's key. Impostors are scored under the TARGET's key, i.e. the worst case
    in which the impostor also knows the PIN. Cosine similarity of the raw embeddings is reported too.
Thresholds: the deployed owner_threshold (0.69) and stranger_threshold (0.66) from sentra/config.py.
"""
import argparse
import glob
import json
import os
import sys
import zlib
from collections import defaultdict

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from periocular import biohash as bh  # noqa: E402
from periocular.liveness import BlinkCounter  # noqa: E402
from research import metrics as M  # noqa: E402
from sentra.config import Config  # noqa: E402

CFG = Config()
MAX_GAP_S = 3.0
ENROL_TASKS = ("enrol", "enrol_glasses")       # the first builds the template, the others add looks
MULTI = {"on": True}                           # score against every enrolled look (best match)


# ---------------------------------------------------------------- loading
def load(root):
    recs = []
    for js in sorted(glob.glob(os.path.join(root, "*", "s*", "*.json"))):
        npz = js[:-5] + ".npz"
        if not os.path.exists(npz):
            continue
        meta = json.load(open(js))
        with np.load(npz) as z:
            data = {k: z[k] for k in z.files if k != "crops"}
        recs.append({"meta": meta, "data": data, "subject": meta["subject"], "session": int(meta["session"]),
                     "task": meta["task"], "kind": meta.get("kind", "genuine")})
    return recs


# ---------------------------------------------------------------- per-frame gating
def frame_at(d, t):
    """Index of the frame recorded at time t (the embedding was computed from it)."""
    return int(np.clip(np.searchsorted(d["t"], t), 0, len(d["t"]) - 1))


def reference_pose(enrol):
    """Median head pose, gaze and open-eye EAR during enrolment (Sentra's 'usual' pose)."""
    d = enrol["data"]
    ok = d["face"]
    return {"pose": np.nanmedian(d["pose"][ok], 0), "gaze": np.nanmedian(d["gaze"][ok], 0),
            "ear": float(np.nanpercentile(d["ear"][ok], 80))}


GATE = {"quality": True}                                     # --no-quality-gate turns the image check off


def usable(d, ref, cfg=CFG):
    """Mask over the embeddings: True where Sentra would add that frame to its window."""
    keep = np.zeros(len(d["emb_t"]), bool)
    for j, t in enumerate(d["emb_t"]):
        i = frame_at(d, t)
        if not d["face"][i] or (GATE["quality"] and not d["quality_ok"][i]):
            continue
        pitch, yaw = d["pose"][i]
        if np.isfinite(pitch) and (abs(pitch - ref["pose"][0]) > cfg.max_pitch_dev
                                   or abs(yaw - ref["pose"][1]) > cfg.max_yaw_dev):
            continue
        g = d["gaze"][i]
        if np.all(np.isfinite(g)) and np.all(np.isfinite(ref["gaze"])) and \
                np.max(np.abs(g - ref["gaze"])) > cfg.max_gaze_dev:
            continue
        if d["ear"][i] < 0.7 * ref["ear"]:           # eyes closed / blinking
            continue
        keep[j] = True
    return keep


def windows(d, keep, size=CFG.window):
    """Non-overlapping windows of `size` usable embeddings, consecutive ones <= MAX_GAP_S apart.
    Returns (mean embeddings (n, dim), end times (n,))."""
    out, ends, cur = [], [], []
    for j in np.where(keep)[0]:
        if cur and d["emb_t"][j] - d["emb_t"][cur[-1]] > MAX_GAP_S:
            cur = []
        cur.append(j)
        if len(cur) == size:
            m = d["emb"][cur].mean(0)
            out.append(m / (np.linalg.norm(m) + 1e-12))
            ends.append(d["emb_t"][j])
            cur = []
    dim = d["emb"].shape[1] if d["emb"].ndim == 2 and len(d["emb"]) else 0
    return (np.array(out) if out else np.zeros((0, dim))), np.array(ends)


# ---------------------------------------------------------------- templates and scores
class Template:
    def __init__(self, subject, enrol):
        d = enrol["data"]
        self.ref = reference_pose(enrol)
        k = usable(d, self.ref)
        e = d["emb"][k] if k.any() else d["emb"]
        m = e.mean(0)
        self.vec = m / np.linalg.norm(m)
        self.P = bh.projection(zlib.crc32(subject.encode()), len(self.vec), bh.N_BITS)
        self.bits = (self.P @ self.vec > 0).astype(np.uint8)
        self.extra_vecs, self.extra_bits = [], []

    def add_look(self, rec):
        """A second enrolment (e.g. with glasses) under the same key; the best match counts."""
        d = rec["data"]
        if not len(d["emb"]):
            return
        k = usable(d, reference_pose(rec))
        e = d["emb"][k] if k.any() else d["emb"]
        m = e.mean(0)
        m = m / np.linalg.norm(m)
        self.extra_vecs.append(m)
        self.extra_bits.append((self.P @ m > 0).astype(np.uint8))

    def biohash(self, W, multi=None):
        if not len(W):
            return np.zeros(0)
        multi = MULTI["on"] if multi is None else multi
        H = W @ self.P.T > 0
        return np.max([(H == b).mean(1) for b in [self.bits] + (self.extra_bits if multi else [])], axis=0)

    def cosine(self, W, multi=None):
        if not len(W):
            return np.zeros(0)
        multi = MULTI["on"] if multi is None else multi
        return np.max([W @ v for v in [self.vec] + (self.extra_vecs if multi else [])], axis=0)


def blinks(d):
    """End times of blinks found by Sentra's blink counter in the per-frame EAR."""
    bc, out = BlinkCounter(), []
    for t, e in zip(d["t"], d["ear"]):
        if not np.isfinite(e):
            continue
        n = bc.blinks
        if bc.update(e) > n:
            out.append(t)
    return np.array(out)


# ---------------------------------------------------------------- analysis
def analyse(recs, n_boot=500):
    by = defaultdict(dict)                                      # (subject, session) -> task -> rec
    for r in recs:
        by[(r["subject"], r["session"])][r["task"]] = r
    tmpl = {k: Template(k[0], v["enrol"]) for k, v in by.items() if "enrol" in v}
    for k, T in tmpl.items():
        for look in ENROL_TASKS[1:]:
            if look in by[k]:
                T.add_look(by[k][look])
    first = {}                                                  # subject -> template of the earliest session
    for (s, ses), t in sorted(tmpl.items()):
        first.setdefault(s, t)

    # usable windows of every genuine-kind recording, gated by the RECORDED person's enrolment pose
    win = []                                                    # dicts: subject, session, task, W, t_end, coverage
    for (s, ses), tasks in by.items():
        own = tmpl.get((s, ses)) or first.get(s)
        if own is None:
            continue
        for task, r in tasks.items():
            if r["kind"] != "genuine" or task in ENROL_TASKS or not len(r["data"]["emb_t"]):
                continue
            k = usable(r["data"], own.ref)
            W, ends = windows(r["data"], k)
            win.append({"subject": s, "session": ses, "task": task, "W": W, "t": ends,
                        "coverage": float(k.mean())})

    rows = []

    def condition(name, sel, same_session=True):
        g, i, gs, is_ = [], [], [], []
        gc, ic = [], []
        for w in sel:
            for (s, ses), T in tmpl.items():
                if same_session and ses != w["session"] and s == w["subject"]:
                    continue
                if not same_session and s == w["subject"] and ses == w["session"]:
                    continue
                if s == w["subject"]:
                    g += list(T.biohash(w["W"]))
                    gc += list(T.cosine(w["W"]))
                    gs += [s] * len(w["W"])
                elif ses == min(x for (y, x) in tmpl if y == s):   # each impostor vs one template per person
                    i += list(T.biohash(w["W"]))
                    ic += list(T.cosine(w["W"]))
                    is_ += [w["subject"]] * len(w["W"])
        if len(g) < 2 or len(i) < 2:
            return
        g, i = np.array(g), np.array(i)
        r = {"condition": name, **M.verification_report(g, i),
             "FRR@deployed": float(np.mean(g < CFG.owner_threshold)),
             "FAR@deployed": float(np.mean(i >= CFG.owner_threshold)),
             "EER_cosine": M.eer(gc, ic)[0],
             "coverage": float(np.mean([w["coverage"] for w in sel])) if sel else 0.0,
             "subjects": len({w["subject"] for w in sel})}
        if len(set(gs)) >= 3:
            r["EER_CI95"] = M.bootstrap_ci(g, i, gs, is_, n_boot=n_boot)
        rows.append(r)

    tasks_seen = sorted({w["task"] for w in win})
    s1 = [w for w in win if w["session"] == 1]
    # genuine scores per task: works with a single volunteer (no impostors needed)
    genuine_rows = []
    for task in tasks_seen:
        sc, sc1, cov = [], [], []
        for w in win:
            T = tmpl.get((w["subject"], w["session"]))
            if w["task"] == task and T is not None:
                sc += list(T.biohash(w["W"]))
                sc1 += list(T.biohash(w["W"], multi=False))
                cov.append(w["coverage"])
        if sc:
            sc, sc1 = np.array(sc), np.array(sc1)
            genuine_rows.append({"task": task, "windows": int(len(sc)), "coverage": float(np.mean(cov)),
                                 "median": float(np.median(sc)), "min": float(sc.min()),
                                 "FRR@deployed": float(np.mean(sc < CFG.owner_threshold)),
                                 "FRR@deployed_one_look": float(np.mean(sc1 < CFG.owner_threshold)),
                                 "stranger_rate": float(np.mean(sc < CFG.stranger_threshold))})

    condition("all tasks, session 1", s1)
    for task in tasks_seen:
        condition(task, [w for w in s1 if w["task"] == task])
    if any(w["session"] > 1 for w in win):
        condition("session 2 vs session-1 template (ageing)", [w for w in win if w["session"] > 1],
                  same_session=False)
    if any(T.extra_bits for T in tmpl.values()):              # ablation: the first enrolment only
        MULTI["on"] = False
        condition("all tasks, session 1, one look only", s1)
        if "glasses" in tasks_seen:
            condition("glasses, one look only", [w for w in s1 if w["task"] == "glasses"])
        MULTI["on"] = True

    # attacks: attack windows vs the impersonated person's template (stolen-PIN worst case not needed:
    # the attacker presents the owner's own face, scored under the owner's key)
    attacks = defaultdict(list)
    attack_blinks = defaultdict(list)
    for r in recs:
        if r["kind"] != "attack":
            continue
        T = first.get(r["subject"])
        if T is None or not len(r["data"]["emb_t"]):
            continue
        k = usable(r["data"], T.ref)
        W, _ = windows(r["data"], k)
        attacks[r["task"]] += list(T.biohash(W))
        dur = r["data"]["t"][-1] - r["data"]["t"][0] if len(r["data"]["t"]) > 1 else 0
        if dur > 0:
            attack_blinks[r["task"]].append(60 * len(blinks(r["data"])) / dur)
    g1 = []
    for w in s1:
        T = tmpl.get((w["subject"], 1))
        if T is not None:
            g1 += list(T.biohash(w["W"]))
    attack_rows = []
    if attacks and g1:
        thr_eer = rows[0]["threshold_EER"] if rows else CFG.owner_threshold
        for name, sc in attacks.items():
            sc = np.array(sc)
            attack_rows.append({"attack": name, "windows": int(len(sc)),
                                "IAPMR@deployed": float(np.mean(sc >= CFG.owner_threshold)) if len(sc) else None,
                                "IAPMR@EER_thr": float(np.mean(sc >= thr_eer)) if len(sc) else None,
                                "blinks_per_min": float(np.mean(attack_blinks[name])) if attack_blinks[name] else None})

    # natural blink rate and prompted-blink detection
    blink_rows = []
    for (s, ses), tasks in by.items():
        if "work" in tasks:
            d = tasks["work"]["data"]
            dur = d["t"][-1] - d["t"][0] if len(d["t"]) > 1 else 0
            if dur > 0:
                blink_rows.append({"subject": s, "session": ses, "blinks_per_min_work": 60 * len(blinks(d)) / dur})
        if "blink" in tasks:
            d = tasks["blink"]["data"]
            b = blinks(d)
            counts = [(int(np.sum((b >= t0) & (b < t0 + 3.0))), int(n)) for t0, n in d["prompts"]]
            if counts:
                row = {"prompted_exact": float(np.mean([c == n for c, n in counts])),
                       "prompted_at_least": float(np.mean([c >= n for c, n in counts]))}
                if blink_rows and blink_rows[-1]["subject"] == s and blink_rows[-1]["session"] == ses:
                    blink_rows[-1].update(row)
                else:
                    blink_rows.append({"subject": s, "session": ses, **row})

    # swap: time from the switch (operator mark) to the first window below the stranger threshold
    swaps = []
    for r in recs:
        if r["task"] != "swap":
            continue
        T = first.get(r["subject"])
        marks = r["data"]["marks"]
        if T is None or not len(marks):
            continue
        k = usable(r["data"], T.ref)
        W, ends = windows(r["data"], k, size=CFG.min_window)
        sc = T.biohash(W)
        after = [(t, s) for t, s in zip(ends, sc) if t > marks[0]]
        hit = next((t for t, s in after if s < CFG.stranger_threshold), None)
        swaps.append({"subject": r["subject"], "other": r["meta"].get("other", ""),
                      "detect_s": None if hit is None else float(hit - marks[0])})

    quality_rows = [{"subject": r["subject"], "session": r["session"], "task": r["task"],
                     "device": r["meta"].get("device", ""), "fps": r["meta"].get("fps"),
                     "face_rate": r["meta"].get("face_rate")} for r in recs]
    return {"verification": rows, "attacks": attack_rows, "blinks": blink_rows, "swaps": swaps,
            "quality": quality_rows, "genuine": genuine_rows,
            "n_subjects": len({r["subject"] for r in recs}), "n_recordings": len(recs)}


def report(res):
    pct = lambda v: "" if v is None else f"{100 * v:.2f}%"  # noqa: E731
    L = ["# Volunteer study results", "",
         f"{res['n_subjects']} volunteers, {res['n_recordings']} recordings. Scores = BioHash similarity "
         f"(impostors under the target's key, i.e. PIN known). Deployed thresholds: owner "
         f"{CFG.owner_threshold}, stranger {CFG.stranger_threshold}.", "",
         "## Verification", "",
         "| Condition | Volunteers | Frames scored | EER | EER 95% CI | FRR @ deployed | FAR @ deployed | "
         "TAR @ FAR 1% | AUC | Accuracy @ EER thr. | EER (cosine) |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in res["verification"]:
        ci = r.get("EER_CI95")
        L.append(f"| {r['condition']} | {r['subjects']} | {pct(r['coverage'])} | {pct(r['EER'])} | "
                 f"{'' if not ci else f'{100 * ci[0]:.1f} to {100 * ci[1]:.1f}%'} | {pct(r['FRR@deployed'])} | "
                 f"{pct(r['FAR@deployed'])} | {pct(r['TAR@FAR=1%'])} | {r['AUC']:.3f} | "
                 f"{pct(r['accuracy_at_EER'])} | {pct(r['EER_cosine'])} |")
    if res.get("genuine"):
        L += ["", "## Genuine scores per task (owner vs own template)", "",
              "| Task | Frames scored | Decisions | Median score | Lowest | Rejected @ owner thr. | "
              "Rejected, first enrolment only | Called stranger |", "|---|---|---|---|---|---|---|---|"]
        for g in res["genuine"]:
            L.append(f"| {g['task']} | {pct(g['coverage'])} | {g['windows']} | {g['median']:.3f} | {g['min']:.3f} | "
                     f"{pct(g['FRR@deployed'])} | {pct(g['FRR@deployed_one_look'])} | {pct(g['stranger_rate'])} |")
    if res["attacks"]:
        L += ["", "## Presentation attacks (face matcher alone, before liveness)", "",
              "| Attack | Windows | IAPMR @ deployed | IAPMR @ EER thr. | Blinks / min |", "|---|---|---|---|---|"]
        for a in res["attacks"]:
            bpm = "" if a["blinks_per_min"] is None else f"{a['blinks_per_min']:.1f}"
            L.append(f"| {a['attack']} | {a['windows']} | {pct(a['IAPMR@deployed'])} | {pct(a['IAPMR@EER_thr'])} | "
                     f"{bpm} |")
    if res["blinks"]:
        b = [x["blinks_per_min_work"] for x in res["blinks"] if "blinks_per_min_work" in x]
        p = [x["prompted_exact"] for x in res["blinks"] if "prompted_exact" in x]
        p2 = [x["prompted_at_least"] for x in res["blinks"] if "prompted_at_least" in x]
        L += ["", "## Blinks", ""]
        if b:
            L.append(f"Natural blink rate while reading: median {np.median(b):.1f} / min "
                     f"(range {min(b):.1f} to {max(b):.1f}).")
        if p:
            L.append(f"Prompted blinks counted exactly right: {100 * np.mean(p):.1f}% of requests; "
                     f"at least the requested number: {100 * np.mean(p2):.1f}%.")
    if res["swaps"]:
        d = [s["detect_s"] for s in res["swaps"] if s["detect_s"] is not None]
        L += ["", "## Seat swaps (intruder takes over)", "",
              f"{len(res['swaps'])} swaps, {len(d)} detected" +
              (f"; time to detect median {np.median(d):.1f} s, max {max(d):.1f} s." if d else ".")]
    q = res["quality"]
    if q:
        L += ["", "## Data quality", "",
              f"Frame rate median {np.median([x['fps'] for x in q if x['fps']]):.1f} fps; "
              f"face found in {100 * np.mean([x['face_rate'] for x in q if x['face_rate'] is not None]):.1f}% "
              "of frames (all recordings)."]
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.join("data", "volunteers"))
    ap.add_argument("--out", default=os.path.join("results", "research"))
    ap.add_argument("--boot", type=int, default=500)
    ap.add_argument("--no-quality-gate", action="store_true",
                    help="score frames Sentra's image-quality check would skip (ablation / blurry test videos)")
    a = ap.parse_args(argv)
    GATE["quality"] = not a.no_quality_gate
    recs = load(a.root)
    if not recs:
        sys.exit(f"No recordings in {a.root}")
    res = analyse(recs, n_boot=a.boot)
    os.makedirs(a.out, exist_ok=True)
    json.dump(res, open(os.path.join(a.out, "volunteers.json"), "w"), indent=2, default=float)
    md = report(res)
    open(os.path.join(a.out, "volunteers.md"), "w", encoding="utf-8").write(md)
    print(md)
    return res


if __name__ == "__main__":
    main()
