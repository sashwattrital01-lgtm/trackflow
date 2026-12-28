"""Unit tests for deterministic statistical and drift primitives."""

from __future__ import annotations

import numpy as np
import pytest

from trackflow.stats import (
    categorical_drift_metrics,
    cohens_d,
    compute_histogram,
    js_divergence_from_proportions,
    ks_asymptotic_pvalue,
    ks_statistic,
    numeric_drift_metrics,
    psi_from_proportions,
    safe_summary_stats,
    total_variation_distance,
    wasserstein_1d,
)


def test_safe_summary_stats_empty_and_normal() -> None:
    empty = safe_summary_stats([], total_rows=5)
    assert empty["count"] == 0
    assert empty["missing_count"] == 5
    assert empty["p50"] is None
    assert empty["mean"] is None

    res = safe_summary_stats([0.0, 10.0, 20.0, 30.0, 40.0], total_rows=6)
    assert res["count"] == 5
    assert res["missing_count"] == 1
    assert res["zero_count"] == 1
    assert res["mean"] == pytest.approx(20.0)
    assert res["p50"] == pytest.approx(20.0)
    assert res["iqr"] == pytest.approx(20.0)


def test_compute_histogram_linear_log_and_constant() -> None:
    vals = np.array([1, 2, 3, 4, 5, 6, 7, 8, 9, 100], dtype=float)
    lin = compute_histogram(vals, bins=5, scale="linear", clip_percentile=0.9)
    assert len(lin["bins"]) == 5
    assert lin["overflow_count"] == 1
    assert sum(b["count"] for b in lin["bins"]) == 9
    assert sum(b["share"] for b in lin["bins"]) == pytest.approx(0.9, abs=1e-4)

    log_h = compute_histogram(vals, bins=5, scale="log10_1p")
    assert log_h["overflow_count"] == 0
    assert sum(b["count"] for b in log_h["bins"]) == 10

    const_h = compute_histogram(np.full(5, 320.0), bins=10, scale="linear")
    assert len(const_h["bins"]) == 1
    assert const_h["bins"][0]["count"] == 5


def test_divergences_and_distances_properties() -> None:
    p = np.array([0.2, 0.3, 0.5])
    q = np.array([0.5, 0.3, 0.2])
    assert psi_from_proportions(p, p) == pytest.approx(0.0, abs=1e-12)
    assert psi_from_proportions(p, q) > 0.0
    assert js_divergence_from_proportions(p, p) == pytest.approx(0.0, abs=1e-12)
    assert js_divergence_from_proportions(p, q) == pytest.approx(
        js_divergence_from_proportions(q, p)
    )
    assert 0.0 <= js_divergence_from_proportions(np.array([1.0, 0.0]), np.array([0.0, 1.0])) <= 1.0
    assert total_variation_distance(p, p) == pytest.approx(0.0)
    assert total_variation_distance(np.array([1.0, 0.0]), np.array([0.0, 1.0])) == pytest.approx(
        1.0
    )
    assert total_variation_distance(p, q) == pytest.approx(0.3)


def test_ks_wasserstein_and_cohens_d() -> None:
    x = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
    y = x + 2.0
    assert ks_statistic(x, x) == pytest.approx(0.0)
    assert ks_asymptotic_pvalue(0.0, len(x), len(x)) == pytest.approx(1.0)
    assert ks_statistic(np.array([1.0, 2.0]), np.array([10.0, 11.0])) == pytest.approx(1.0)
    assert wasserstein_1d(x, y) == pytest.approx(2.0)
    assert cohens_d(x, x) == pytest.approx(0.0)
    assert cohens_d(x, y) > 0.0


def test_numeric_and_categorical_drift() -> None:
    rng = np.random.default_rng(42)
    ref = rng.normal(loc=200.0, scale=20.0, size=2000)
    same = rng.normal(loc=200.0, scale=20.0, size=2000)
    shifted = rng.normal(loc=240.0, scale=20.0, size=2000)

    d_same = numeric_drift_metrics(ref, same)
    assert d_same["severity"] == "stable"
    assert d_same["psi"] < 0.05

    d_shift = numeric_drift_metrics(ref, shifted)
    assert d_shift["severity"] == "high"
    assert d_shift["psi"] > 0.25
    assert d_shift["smd"] > 1.5

    d_empty = numeric_drift_metrics(np.array([]), shifted)
    assert d_empty["severity"] == "insufficient_data"
    assert d_empty["psi"] is None

    # All-zero degenerate feature should not crash
    d_zero = numeric_drift_metrics(np.zeros(50), np.zeros(50), log1p_transform=True)
    assert d_zero["psi"] == pytest.approx(0.0)
    assert d_zero["severity"] == "stable"

    cat = categorical_drift_metrics(
        {"Rock": 500, "Electronic": 500},
        {"Rock": 300, "Electronic": 700},
    )
    assert cat["severity"] in {"moderate", "high"}
    assert cat["total_variation_distance"] == pytest.approx(0.2)
    by_cat = {r["category"]: r for r in cat["categories"]}
    assert by_cat["Electronic"]["delta_pp"] == pytest.approx(20.0)
    assert by_cat["Rock"]["delta_pp"] == pytest.approx(-20.0)
