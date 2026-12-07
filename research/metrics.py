"""Biometric evaluation metrics for the research experiments.

Three families, each following the usual standard so results can be compared with papers:

* Verification (ISO/IEC 19795-1 style): FAR, FRR, EER, TAR/FRR at a fixed FAR, AUC, d',
  accuracy, with subject-level bootstrap confidence intervals.
* Presentation attacks (ISO/IEC 30107-3): APCER, BPCER, ACER, BPCER at a fixed APCER.
* Continuous authentication: time to detect an impostor, false locks per hour of genuine use,
  and ANIA / ANGA (average number of impostor / genuine observations before a lock,
  Mondal & Bours 2017).

Convention: higher score = more likely genuine (or bona fide). Every function takes plain
NumPy arrays so any experiment (periocular, iris, gaze, rPPG, fused) can use it.
"""
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence

import numpy as np


# ---------------------------------------------------------------- verification
def far_frr(genuine, impostor, thresholds=None):
    """FAR and FRR at each threshold. Accept when score >= threshold.
    Returns (thresholds, far, frr), thresholds ascending."""
    g = np.sort(np.asarray(genuine, dtype=float))
    i = np.sort(np.asarray(impostor, dtype=float))
    if thresholds is None:
        thresholds = np.unique(np.r_[g, i, np.inf])
    t = np.asarray(thresholds, dtype=float)
    frr = np.searchsorted(g, t, side="left") / len(g)          # genuine below threshold -> rejected
    far = 1 - np.searchsorted(i, t, side="left") / len(i)      # impostor at/above threshold -> accepted
    return t, far, frr


def eer(genuine, impostor):
    """Equal error rate and its threshold, interpolated where FAR and FRR cross."""
    t, far, frr = far_frr(genuine, impostor)
    d = far - frr                                              # decreasing in t
    k = int(np.argmax(d <= 0))                                 # first threshold with FAR <= FRR
    if k == 0:
        return float((far[0] + frr[0]) / 2), float(t[0])
    d0, d1 = d[k - 1], d[k]
    w = d0 / (d0 - d1) if d0 != d1 else 0.5
    e = (1 - w) * (far[k - 1] + frr[k - 1]) / 2 + w * (far[k] + frr[k]) / 2
    thr = t[k - 1] + w * (t[k] - t[k - 1]) if np.isfinite(t[k]) else t[k - 1]
    return float(e), float(thr)


def threshold_at_far(impostor, target_far):
    """Smallest threshold whose FAR is <= target_far."""
    i = np.sort(np.asarray(impostor, dtype=float))
    n = len(i)
    k = int(np.ceil(n * (1 - target_far)))                     # at most n*target impostors accepted
    if k >= n:
        return float(np.nextafter(i[-1], np.inf))
    return float(np.nextafter(i[k - 1], np.inf)) if k > 0 else float(i[0])


def frr_at_far(genuine, impostor, target_far):
    thr = threshold_at_far(impostor, target_far)
    return float(np.mean(np.asarray(genuine) < thr)), thr


def auc(genuine, impostor):
    """Area under the ROC curve = P(genuine score > impostor score), ties count half."""
    g = np.asarray(genuine, dtype=float)
    i = np.asarray(impostor, dtype=float)
    s = np.r_[g, i]
    order = np.argsort(s, kind="mergesort")
    ranks = np.empty(len(s))
    ranks[order] = np.arange(1, len(s) + 1)
    # average ranks for ties
    _, inv, cnt = np.unique(s, return_inverse=True, return_counts=True)
    sums = np.bincount(inv, weights=ranks)
    ranks = (sums / cnt)[inv]
    return float((ranks[: len(g)].sum() - len(g) * (len(g) + 1) / 2) / (len(g) * len(i)))


def d_prime(genuine, impostor):
    g, i = np.asarray(genuine, float), np.asarray(impostor, float)
    return float(abs(g.mean() - i.mean()) / np.sqrt((g.var() + i.var()) / 2))


def accuracy_at(genuine, impostor, threshold):
    """Share of all comparisons decided correctly, and the class-balanced version
    (the plain one depends on how many impostor pairs there are, so report both)."""
    g, i = np.asarray(genuine), np.asarray(impostor)
    tp, tn = (g >= threshold).sum(), (i < threshold).sum()
    return float((tp + tn) / (len(g) + len(i))), float((tp / len(g) + tn / len(i)) / 2)


FAR_POINTS = (1e-2, 1e-3)


def verification_report(genuine, impostor, far_points: Sequence[float] = FAR_POINTS) -> Dict[str, float]:
    """Every number a verification results table needs, from one set of scores."""
    e, thr = eer(genuine, impostor)
    acc, bacc = accuracy_at(genuine, impostor, thr)
    out = {"EER": e, "threshold_EER": thr, "AUC": auc(genuine, impostor), "d_prime": d_prime(genuine, impostor),
           "accuracy_at_EER": acc, "balanced_accuracy_at_EER": bacc,
           "n_genuine": int(len(genuine)), "n_impostor": int(len(impostor))}
    for f in far_points:
        frr, t = frr_at_far(genuine, impostor, f)
        tag = f"{f * 100:g}%"
        out[f"FRR@FAR={tag}"] = frr
        out[f"TAR@FAR={tag}"] = 1 - frr
        out[f"threshold@FAR={tag}"] = t
    return out


def bootstrap_ci(genuine, impostor, genuine_subject, impostor_subject, stat=lambda g, i: eer(g, i)[0],
                 n_boot=1000, alpha=0.05, seed=0):
    """Confidence interval by resampling SUBJECTS, not individual scores: comparisons of the
    same person are correlated, so resampling scores gives intervals that are too narrow.
    impostor_subject = the subject each impostor comparison is charged to (e.g. the probe's)."""
    g, i = np.asarray(genuine, float), np.asarray(impostor, float)
    gs, is_ = np.asarray(genuine_subject), np.asarray(impostor_subject)
    subjects = np.unique(np.r_[gs, is_])
    g_by = {s: g[gs == s] for s in subjects}
    i_by = {s: i[is_ == s] for s in subjects}
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(n_boot):
        pick = rng.choice(subjects, size=len(subjects), replace=True)
        gb = np.concatenate([g_by[s] for s in pick])
        ib = np.concatenate([i_by[s] for s in pick])
        if len(gb) and len(ib):
            vals.append(stat(gb, ib))
    lo, hi = np.quantile(vals, [alpha / 2, 1 - alpha / 2])
    return float(lo), float(hi)


def det_points(genuine, impostor):
    """(FAR, FRR) pairs for a DET or ROC plot."""
    _, far, frr = far_frr(genuine, impostor)
    return far, frr


# ---------------------------------------------------------------- presentation attacks
def pad_report(bona_fide, attacks: Dict[str, Sequence[float]], threshold=None, bpcer_at=(0.05, 0.10)):
    """ISO/IEC 30107-3. Scores: higher = more likely a live person.
    APCER is computed per attack type (photo, screen replay, ...) and the WORST one is reported,
    as the standard asks. threshold=None -> the threshold where worst-APCER = BPCER."""
    bf = np.asarray(bona_fide, float)
    atk = {k: np.asarray(v, float) for k, v in attacks.items()}

    def apcer(t):
        return {k: float(np.mean(v >= t)) for k, v in atk.items()}

    def bpcer(t):
        return float(np.mean(bf < t))

    if threshold is None:
        cands = np.unique(np.r_[bf, *atk.values()])
        gaps = [abs(max(apcer(t).values()) - bpcer(t)) for t in cands]
        threshold = float(cands[int(np.argmin(gaps))])
    per = apcer(threshold)
    out = {"threshold": float(threshold), "APCER_max": max(per.values()), "BPCER": bpcer(threshold),
           **{f"APCER[{k}]": v for k, v in per.items()}}
    out["ACER"] = (out["APCER_max"] + out["BPCER"]) / 2
    allatk = np.concatenate(list(atk.values()))
    for a in bpcer_at:                                          # BPCER at a fixed APCER, e.g. BPCER20 = 5%
        t = threshold_at_far(allatk, a)
        out[f"BPCER@APCER={a * 100:g}%"] = bpcer(t)
    return out


# ---------------------------------------------------------------- continuous authentication
@dataclass
class Session:
    """One recorded session: per-observation timestamps (s), whether the person at the screen was
    the genuine user, and whether the system had locked at that observation."""
    t: Sequence[float]
    genuine: Sequence[bool]
    locked: Sequence[bool]
    name: str = ""


@dataclass
class ContinuousReport:
    impostor_runs: int = 0
    impostors_caught: int = 0
    time_to_detect_s: List[float] = field(default_factory=list)
    obs_to_detect: List[int] = field(default_factory=list)
    genuine_hours: float = 0.0
    false_locks: int = 0
    genuine_obs_between_false_locks: List[int] = field(default_factory=list)

    def summary(self) -> Dict[str, Optional[float]]:
        ttd = np.asarray(self.time_to_detect_s, float)
        return {
            "impostor_runs": self.impostor_runs,
            "impostor_detection_rate": self.impostors_caught / self.impostor_runs if self.impostor_runs else None,
            "time_to_detect_median_s": float(np.median(ttd)) if len(ttd) else None,
            "time_to_detect_p95_s": float(np.quantile(ttd, 0.95)) if len(ttd) else None,
            "ANIA": float(np.mean(self.obs_to_detect)) if self.obs_to_detect else None,
            "genuine_hours": self.genuine_hours,
            "false_locks": self.false_locks,
            "false_locks_per_hour": self.false_locks / self.genuine_hours if self.genuine_hours else None,
            "ANGA": (float(np.mean(self.genuine_obs_between_false_locks))
                     if self.genuine_obs_between_false_locks else None),
        }


def continuous_report(sessions: Iterable[Session], max_gap_s=5.0) -> ContinuousReport:
    """Walk each session in time order.
    * An impostor run starts when the person changes from genuine (or nobody) to an impostor;
      it is caught at the first locked observation inside the run.
    * A false lock = the system goes from unlocked to locked while the genuine user is there.
    Gaps longer than max_gap_s (recording paused) are not counted as genuine time."""
    r = ContinuousReport()
    for s in sessions:
        t = np.asarray(s.t, float)
        gen = np.asarray(s.genuine, bool)
        lock = np.asarray(s.locked, bool)
        run_start, run_obs = None, 0
        since_lock = 0
        for k in range(len(t)):
            if k:
                dt = t[k] - t[k - 1]
                if gen[k] and gen[k - 1] and not lock[k - 1] and dt <= max_gap_s:
                    r.genuine_hours += dt / 3600
            if not gen[k]:                                     # impostor at the screen
                if run_start is None and not lock[k]:
                    run_start, run_obs = t[k], 0
                    r.impostor_runs += 1
                if run_start is not None:
                    run_obs += 1
                    if lock[k]:
                        r.impostors_caught += 1
                        r.time_to_detect_s.append(t[k] - run_start)
                        r.obs_to_detect.append(run_obs)
                        run_start = None
            else:
                run_start = None
                if lock[k] and k and not lock[k - 1]:
                    r.false_locks += 1
                    r.genuine_obs_between_false_locks.append(since_lock)
                    since_lock = 0
                elif not lock[k]:
                    since_lock += 1
    return r


# ---------------------------------------------------------------- tables
def markdown_table(rows: List[Dict], cols: Sequence[str], pct: Iterable[str] = ()) -> str:
    """rows -> a markdown table; columns named in pct are printed as percentages."""
    pct = set(pct)

    def fmt(c, v):
        if v is None:
            return ""
        if isinstance(v, (tuple, list)) and len(v) == 2:       # (low, high) interval
            return f"{fmt(c, v[0])} to {fmt(c, v[1])}"
        if c in pct:
            return f"{100 * v:.2f}%"
        return f"{v:.3f}" if isinstance(v, float) else str(v)
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(fmt(c, r.get(c)) for c in cols) + " |" for r in rows]
    return "\n".join(lines)
