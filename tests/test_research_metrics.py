"""Checks for research/metrics.py against hand-worked cases and scikit-learn."""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from research import metrics as M  # noqa: E402


def test_far_frr_on_a_hand_worked_case():
    g, i = [0.6, 0.7, 0.8, 0.9], [0.1, 0.2, 0.3, 0.65]
    t, far, frr = M.far_frr(g, i, thresholds=[0.5, 0.66, 0.75])
    assert far.tolist() == [0.25, 0.0, 0.0]
    assert frr.tolist() == [0.0, 0.25, 0.5]


def test_perfect_separation_has_zero_eer_and_unit_auc():
    g, i = np.linspace(0.8, 1, 50), np.linspace(0, 0.3, 50)
    e, thr = M.eer(g, i)
    assert e == 0.0 and 0.3 < thr <= 0.8
    assert M.auc(g, i) == 1.0


def test_identical_distributions_give_eer_near_half():
    rng = np.random.default_rng(1)
    g, i = rng.normal(0, 1, 20000), rng.normal(0, 1, 20000)
    assert abs(M.eer(g, i)[0] - 0.5) < 0.02
    assert abs(M.auc(g, i) - 0.5) < 0.02


def test_eer_and_auc_match_scikit_learn():
    from sklearn.metrics import roc_auc_score, roc_curve
    rng = np.random.default_rng(2)
    g, i = rng.normal(1.5, 1, 3000), rng.normal(0, 1, 9000)
    lab = np.r_[np.ones(len(g)), np.zeros(len(i))]
    fpr, tpr, _ = roc_curve(lab, np.r_[g, i])
    fnr = 1 - tpr
    k = np.argmin(np.abs(fpr - fnr))
    assert abs(M.eer(g, i)[0] - (fpr[k] + fnr[k]) / 2) < 2e-3
    assert abs(M.auc(g, i) - roc_auc_score(lab, np.r_[g, i])) < 1e-9


def test_eer_for_gaussians_matches_theory():
    from scipy.stats import norm
    rng = np.random.default_rng(3)
    g, i = rng.normal(2, 1, 200000), rng.normal(0, 1, 200000)
    assert abs(M.eer(g, i)[0] - norm.cdf(-1)) < 3e-3          # crossing at 1 -> EER = Phi(-1)


def test_frr_at_far_respects_the_far_target():
    rng = np.random.default_rng(4)
    g, i = rng.normal(2, 1, 5000), rng.normal(0, 1, 5000)
    for target in (0.01, 0.001):
        frr, thr = M.frr_at_far(g, i, target)
        assert np.mean(i >= thr) <= target
        assert 0 <= frr <= 1


def test_report_has_every_column_a_paper_needs():
    rng = np.random.default_rng(5)
    r = M.verification_report(rng.normal(2, 1, 500), rng.normal(0, 1, 2000))
    for k in ["EER", "AUC", "d_prime", "accuracy_at_EER", "balanced_accuracy_at_EER",
              "FRR@FAR=1%", "TAR@FAR=1%", "FRR@FAR=0.1%", "TAR@FAR=0.1%"]:
        assert k in r
    assert abs(r["TAR@FAR=1%"] + r["FRR@FAR=1%"] - 1) < 1e-12


def test_subject_bootstrap_interval_contains_the_estimate():
    rng = np.random.default_rng(6)
    subj = np.repeat(np.arange(40), 25)
    g = rng.normal(2, 1, len(subj)) + rng.normal(0, 0.5, 40)[subj]   # per-person offset = correlation
    i = rng.normal(0, 1, len(subj))
    lo, hi = M.bootstrap_ci(g, i, subj, subj, n_boot=300)
    e = M.eer(g, i)[0]
    assert lo <= e <= hi and hi - lo > 0


def test_pad_report_reports_the_worst_attack():
    bf = np.linspace(0.6, 1.0, 100)
    attacks = {"print": np.linspace(0.0, 0.3, 100), "replay": np.linspace(0.2, 0.7, 100)}
    r = M.pad_report(bf, attacks, threshold=0.65)
    assert r["APCER[print]"] == 0.0
    assert r["APCER_max"] == r["APCER[replay]"] > 0
    assert r["BPCER"] == pytest.approx(np.mean(bf < 0.65))
    assert r["ACER"] == pytest.approx((r["APCER_max"] + r["BPCER"]) / 2)


def test_continuous_report_times_detection_and_counts_false_locks():
    t = np.arange(0, 40, 1.0)
    genuine = np.ones(40, bool)
    genuine[20:30] = False                                   # impostor sits down at t=20
    locked = np.zeros(40, bool)
    locked[8] = True                                          # one false lock while the owner works
    locked[23:30] = True                                      # impostor locked out at t=23
    r = M.continuous_report([M.Session(t, genuine, locked)]).summary()
    assert r["impostor_runs"] == 1 and r["impostor_detection_rate"] == 1.0
    assert r["time_to_detect_median_s"] == 3.0
    assert r["ANIA"] == 4                                     # observations at t=20,21,22,23
    assert r["false_locks"] == 1
    assert r["false_locks_per_hour"] == pytest.approx(1 / ((40 - 10 - 2) / 3600), rel=0.1)


def test_an_impostor_never_locked_out_counts_as_missed():
    t = np.arange(0, 10, 1.0)
    genuine = np.array([True] * 5 + [False] * 5)
    r = M.continuous_report([M.Session(t, genuine, np.zeros(10, bool))]).summary()
    assert r["impostor_runs"] == 1 and r["impostor_detection_rate"] == 0.0
    assert r["time_to_detect_median_s"] is None


def test_iris_diameter_and_texture_on_a_drawn_iris():
    import cv2
    from research.iris_size import RIGHT_IRIS, iris_diameter, texture
    pts = np.zeros((478, 2), np.float32)
    c = np.array([100.0, 80.0])
    pts[RIGHT_IRIS] = [c, c + [12, 0], c + [0, -12], c + [-12, 0], c + [0, 12]]   # radius 12 px
    d, centre = iris_diameter(pts, RIGHT_IRIS)
    assert d == 24.0 and tuple(centre) == (100.0, 80.0)
    flat = np.full((160, 200), 120, np.uint8)
    striped = flat.copy()
    striped[:, ::2] = 60                                       # fine radial-ish detail
    assert texture(flat, centre, d) == 0.0
    assert texture(striped, centre, d) > 10
    assert texture(flat, np.array([2.0, 2.0]), d) == 0.0       # disk outside the frame -> 0, no crash
