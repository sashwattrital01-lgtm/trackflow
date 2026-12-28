"""Pure NumPy deterministic statistical helpers for EDA, comparisons, and drift."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from trackflow.config import PSI_HIGH_THRESHOLD, PSI_MODERATE_THRESHOLD

_EPS = 1e-6


def _clean_finite(values: np.ndarray | list[float]) -> np.ndarray:
    arr = np.asarray(values, dtype=np.float64)
    if arr.size == 0:
        return arr
    return arr[np.isfinite(arr)]


def _round_or_none(value: float | None, digits: int = 4) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return round(float(value), digits)


def safe_summary_stats(values: np.ndarray | list[float], *, total_rows: int) -> dict[str, Any]:
    """Compute exact quantiles and dispersion; return nulls rather than NaN/Inf on empty input."""
    arr = _clean_finite(values)
    n = int(arr.size)
    missing = max(0, int(total_rows) - n)
    if n == 0:
        return {
            "count": 0,
            "missing_count": missing,
            "zero_count": 0,
            "mean": None,
            "std": None,
            "min": None,
            "p05": None,
            "p25": None,
            "p50": None,
            "p75": None,
            "p90": None,
            "p95": None,
            "p99": None,
            "max": None,
            "iqr": None,
        }
    q = np.quantile(arr, [0.0, 0.05, 0.25, 0.50, 0.75, 0.90, 0.95, 0.99, 1.0])
    std = float(np.std(arr, ddof=1)) if n > 1 else 0.0
    return {
        "count": n,
        "missing_count": missing,
        "zero_count": int(np.sum(arr == 0.0)),
        "mean": _round_or_none(float(np.mean(arr))),
        "std": _round_or_none(std),
        "min": _round_or_none(float(q[0])),
        "p05": _round_or_none(float(q[1])),
        "p25": _round_or_none(float(q[2])),
        "p50": _round_or_none(float(q[3])),
        "p75": _round_or_none(float(q[4])),
        "p90": _round_or_none(float(q[5])),
        "p95": _round_or_none(float(q[6])),
        "p99": _round_or_none(float(q[7])),
        "max": _round_or_none(float(q[8])),
        "iqr": _round_or_none(float(q[4] - q[2])),
    }


def compute_histogram(
    values: np.ndarray | list[float],
    *,
    bins: int = 20,
    scale: str = "linear",
    clip_percentile: float | None = None,
    total_rows: int | None = None,
) -> dict[str, Any]:
    """Compute deterministic histogram with explicit bin edges and overflow accounting."""
    raw = _clean_finite(values)
    n_total = int(raw.size)
    row_denom = n_total if total_rows is None else int(total_rows)
    if n_total == 0:
        return {
            "scale": scale,
            "bins": [],
            "underflow_count": 0,
            "overflow_count": 0,
            "stats": safe_summary_stats(raw, total_rows=row_denom),
        }

    underflow = 0
    overflow = 0
    if scale == "log10_1p":
        work = np.log10(np.maximum(raw, 0.0) + 1.0)
        lo = float(np.min(work))
        hi = float(np.max(work))
    else:
        lo = float(np.min(raw))
        hi = float(
            np.quantile(raw, clip_percentile) if clip_percentile is not None else np.max(raw)
        )
        work = raw
        if hi < lo:
            hi = lo

    if math.isclose(lo, hi):
        edges = np.array([lo, lo + 1.0], dtype=np.float64)
        counts = np.array([int(work.size)], dtype=np.int64)
    else:
        edges = np.linspace(lo, hi, bins + 1, dtype=np.float64)
        in_range = (work >= lo) & (work <= hi)
        underflow = int(np.sum(work < lo))
        overflow = int(np.sum(work > hi))
        counts, _ = np.histogram(work[in_range], bins=edges)

    bin_rows: list[dict[str, Any]] = []
    for idx, count in enumerate(counts):
        c = int(count)
        left = float(edges[idx])
        right = float(edges[idx + 1])
        display_left = (10.0**left - 1.0) if scale == "log10_1p" else left
        display_right = (10.0**right - 1.0) if scale == "log10_1p" else right
        bin_rows.append(
            {
                "bin_index": idx,
                "edge_low": round(display_left, 4),
                "edge_high": round(display_right, 4),
                "transform_low": round(left, 6),
                "transform_high": round(right, 6),
                "count": c,
                "share": round(c / n_total, 6),
            }
        )

    return {
        "scale": scale,
        "bins": bin_rows,
        "underflow_count": underflow,
        "overflow_count": overflow,
        "stats": safe_summary_stats(raw, total_rows=row_denom),
    }


def psi_from_proportions(p: np.ndarray, q: np.ndarray) -> float:
    """Population Stability Index: sum((q_i - p_i) * ln(q_i / p_i)) with epsilon smoothing."""
    p_s = np.clip(p.astype(np.float64), _EPS, None)
    q_s = np.clip(q.astype(np.float64), _EPS, None)
    p_s = p_s / p_s.sum()
    q_s = q_s / q_s.sum()
    return float(np.sum((q_s - p_s) * np.log(q_s / p_s)))


def js_divergence_from_proportions(p: np.ndarray, q: np.ndarray) -> float:
    """Jensen-Shannon divergence bounded in [0, 1] using base-2 logarithms."""
    p_s = np.asarray(p, dtype=np.float64)
    q_s = np.asarray(q, dtype=np.float64)
    if p_s.sum() <= 0 or q_s.sum() <= 0:
        return 0.0
    p_n = p_s / p_s.sum()
    q_n = q_s / q_s.sum()
    m = 0.5 * (p_n + q_n)

    def _kl(a: np.ndarray, b: np.ndarray) -> float:
        mask = a > 0
        return float(np.sum(a[mask] * np.log2(a[mask] / b[mask])))

    val = 0.5 * _kl(p_n, m) + 0.5 * _kl(q_n, m)
    return float(max(0.0, min(1.0, val)))


def total_variation_distance(p: np.ndarray, q: np.ndarray) -> float:
    """Total variation distance 0.5 * sum(|p_i - q_i|), bounded in [0, 1]."""
    p_s = np.asarray(p, dtype=np.float64)
    q_s = np.asarray(q, dtype=np.float64)
    if p_s.sum() <= 0 or q_s.sum() <= 0:
        return 0.0
    return float(0.5 * np.sum(np.abs(p_s / p_s.sum() - q_s / q_s.sum())))


def ks_statistic(a: np.ndarray, b: np.ndarray) -> float | None:
    """Exact two-sample Kolmogorov-Smirnov supremum statistic D in [0, 1]."""
    x = _clean_finite(a)
    y = _clean_finite(b)
    if x.size == 0 or y.size == 0:
        return None
    xs = np.sort(x)
    ys = np.sort(y)
    data_all = np.concatenate([xs, ys])
    cdf_x = np.searchsorted(xs, data_all, side="right") / xs.size
    cdf_y = np.searchsorted(ys, data_all, side="right") / ys.size
    return float(np.max(np.abs(cdf_x - cdf_y)))


def ks_asymptotic_pvalue(d: float | None, n1: int, n2: int) -> float | None:
    """Asymptotic Kolmogorov survival probability approximation (no SciPy required)."""
    if d is None or n1 <= 0 or n2 <= 0:
        return None
    if d <= 0.0:
        return 1.0
    en = math.sqrt((n1 * n2) / (n1 + n2))
    lam = (en + 0.12 + 0.11 / en) * d
    if lam <= 0.0:
        return 1.0
    # Convergent alternating series: 2 * sum_{k=1..inf} (-1)^{k-1} exp(-2 k^2 lam^2)
    total = 0.0
    for k in range(1, 101):
        term = math.exp(-2.0 * (k * k) * (lam * lam))
        total += term if (k % 2 == 1) else -term
        if term < 1e-12:
            break
    return float(max(0.0, min(1.0, 2.0 * total)))


def wasserstein_1d(a: np.ndarray, b: np.ndarray) -> float | None:
    """Exact 1D Wasserstein-1 (earth mover's) distance between empirical distributions."""
    x = _clean_finite(a)
    y = _clean_finite(b)
    if x.size == 0 or y.size == 0:
        return None
    xs = np.sort(x)
    ys = np.sort(y)
    all_values = np.concatenate([xs, ys])
    all_values.sort(kind="mergesort")
    deltas = np.diff(all_values)
    if deltas.size == 0:
        return 0.0
    cdf_x = np.searchsorted(xs, all_values[:-1], side="right") / xs.size
    cdf_y = np.searchsorted(ys, all_values[:-1], side="right") / ys.size
    return float(np.sum(np.abs(cdf_x - cdf_y) * deltas))


def cohens_d(a: np.ndarray, b: np.ndarray) -> float | None:
    """Standardized mean difference (b - a) / pooled_sd."""
    x = _clean_finite(a)
    y = _clean_finite(b)
    if x.size < 2 or y.size < 2:
        return None
    vx = float(np.var(x, ddof=1))
    vy = float(np.var(y, ddof=1))
    pooled = math.sqrt(((x.size - 1) * vx + (y.size - 1) * vy) / (x.size + y.size - 2))
    if pooled <= 0.0:
        return 0.0
    return float((float(np.mean(y)) - float(np.mean(x))) / pooled)


def drift_severity(psi_value: float | None) -> str:
    """Classify PSI into standard monitoring bands."""
    if psi_value is None or not math.isfinite(psi_value):
        return "insufficient_data"
    if psi_value >= PSI_HIGH_THRESHOLD:
        return "high"
    if psi_value >= PSI_MODERATE_THRESHOLD:
        return "moderate"
    return "stable"


def numeric_drift_metrics(
    reference: np.ndarray,
    compare: np.ndarray,
    *,
    log1p_transform: bool = False,
    n_bins: int = 10,
) -> dict[str, Any]:
    """Compute reference-anchored quantile-bin PSI, JS, KS, Wasserstein, and SMD."""
    ref_raw = _clean_finite(reference)
    cmp_raw = _clean_finite(compare)
    if ref_raw.size == 0 or cmp_raw.size == 0:
        return {
            "reference_count": int(ref_raw.size),
            "compare_count": int(cmp_raw.size),
            "reference_mean": _round_or_none(float(np.mean(ref_raw))) if ref_raw.size else None,
            "compare_mean": _round_or_none(float(np.mean(cmp_raw))) if cmp_raw.size else None,
            "reference_median": _round_or_none(float(np.median(ref_raw))) if ref_raw.size else None,
            "compare_median": _round_or_none(float(np.median(cmp_raw))) if cmp_raw.size else None,
            "median_shift": None,
            "iqr_ratio": None,
            "smd": None,
            "psi": None,
            "js_divergence": None,
            "ks_statistic": None,
            "ks_pvalue": None,
            "wasserstein_1": None,
            "transform": "log1p" if log1p_transform else "raw",
            "severity": "insufficient_data",
        }

    ref_work = np.log1p(np.maximum(ref_raw, 0.0)) if log1p_transform else ref_raw
    cmp_work = np.log1p(np.maximum(cmp_raw, 0.0)) if log1p_transform else cmp_raw

    # Anchor bin edges on reference quantiles for stable period-over-period comparisons.
    edges = np.unique(np.quantile(ref_work, np.linspace(0.0, 1.0, n_bins + 1)))
    if edges.size < 2:
        p_counts = np.array([float(ref_work.size)], dtype=np.float64)
        q_counts = np.array([float(cmp_work.size)], dtype=np.float64)
        psi_val = 0.0
        js_val = 0.0
    else:
        inner = edges[1:-1]
        bin_edges = np.concatenate([[-np.inf], inner, [np.inf]])
        p_counts, _ = np.histogram(ref_work, bins=bin_edges)
        q_counts, _ = np.histogram(cmp_work, bins=bin_edges)
        p_prop = p_counts / ref_work.size
        q_prop = q_counts / cmp_work.size
        psi_val = psi_from_proportions(p_prop, q_prop)
        js_val = js_divergence_from_proportions(p_prop, q_prop)

    ks_val = ks_statistic(ref_work, cmp_work)
    ks_p = ks_asymptotic_pvalue(ks_val, int(ref_work.size), int(cmp_work.size))
    w1_val = wasserstein_1d(ref_work, cmp_work)
    smd_val = cohens_d(ref_work, cmp_work)

    ref_q = np.quantile(ref_raw, [0.25, 0.50, 0.75])
    cmp_q = np.quantile(cmp_raw, [0.25, 0.50, 0.75])
    ref_iqr = float(ref_q[2] - ref_q[0])
    cmp_iqr = float(cmp_q[2] - cmp_q[0])
    iqr_ratio = (cmp_iqr / ref_iqr) if ref_iqr > 0 else None

    return {
        "reference_count": int(ref_raw.size),
        "compare_count": int(cmp_raw.size),
        "reference_mean": _round_or_none(float(np.mean(ref_raw))),
        "compare_mean": _round_or_none(float(np.mean(cmp_raw))),
        "reference_median": _round_or_none(float(ref_q[1])),
        "compare_median": _round_or_none(float(cmp_q[1])),
        "median_shift": _round_or_none(float(cmp_q[1] - ref_q[1])),
        "iqr_ratio": _round_or_none(iqr_ratio),
        "smd": _round_or_none(smd_val),
        "psi": _round_or_none(psi_val, 5),
        "js_divergence": _round_or_none(js_val, 5),
        "ks_statistic": _round_or_none(ks_val, 5),
        "ks_pvalue": _round_or_none(ks_p, 6),
        "wasserstein_1": _round_or_none(w1_val, 5),
        "transform": "log1p" if log1p_transform else "raw",
        "severity": drift_severity(psi_val),
    }


def categorical_drift_metrics(
    ref_counts: dict[str, int],
    cmp_counts: dict[str, int],
    *,
    top_n: int = 12,
) -> dict[str, Any]:
    """Compute PSI, JS divergence, TVD, and category share shifts between two periods."""
    categories = sorted(set(ref_counts) | set(cmp_counts))
    ref_total = sum(ref_counts.values())
    cmp_total = sum(cmp_counts.values())
    if not categories or ref_total == 0 or cmp_total == 0:
        return {
            "reference_count": ref_total,
            "compare_count": cmp_total,
            "category_count": len(categories),
            "psi": None,
            "js_divergence": None,
            "total_variation_distance": None,
            "severity": "insufficient_data",
            "categories": [],
        }

    p = np.array([ref_counts.get(c, 0) / ref_total for c in categories], dtype=np.float64)
    q = np.array([cmp_counts.get(c, 0) / cmp_total for c in categories], dtype=np.float64)
    psi_val = psi_from_proportions(p, q)
    js_val = js_divergence_from_proportions(p, q)
    tvd_val = total_variation_distance(p, q)

    rows = []
    for idx, cat in enumerate(categories):
        rc = int(ref_counts.get(cat, 0))
        cc = int(cmp_counts.get(cat, 0))
        rs = float(p[idx])
        cs = float(q[idx])
        rows.append(
            {
                "category": cat,
                "reference_count": rc,
                "compare_count": cc,
                "reference_share": round(rs, 6),
                "compare_share": round(cs, 6),
                "delta_pp": round((cs - rs) * 100.0, 3),
                "abs_delta_pp": abs((cs - rs) * 100.0),
            }
        )
    rows.sort(key=lambda r: (-r["abs_delta_pp"], r["category"]))
    trimmed = [
        {k: v for k, v in r.items() if k != "abs_delta_pp"}
        for r in rows[:top_n]
    ]

    return {
        "reference_count": int(ref_total),
        "compare_count": int(cmp_total),
        "category_count": len(categories),
        "psi": _round_or_none(psi_val, 5),
        "js_divergence": _round_or_none(js_val, 5),
        "total_variation_distance": _round_or_none(tvd_val, 5),
        "severity": drift_severity(psi_val),
        "categories": trimmed,
    }
