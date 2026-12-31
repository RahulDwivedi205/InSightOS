"""Forecast error metrics (PRD 7.1). All ignore positions where the actual is not observed."""

from __future__ import annotations

import numpy as np


def _pair(actual: np.ndarray, pred: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    keep = np.isfinite(actual) & np.isfinite(pred)
    return actual[keep], pred[keep]


def wape(actual: np.ndarray, pred: np.ndarray) -> float | None:
    """Sum of absolute errors / sum of actual units. Undefined when actual units sum to zero."""
    a, p = _pair(actual, pred)
    total = a.sum()
    return float(np.abs(a - p).sum() / total) if total > 0 else None


def mae(actual: np.ndarray, pred: np.ndarray) -> float | None:
    a, p = _pair(actual, pred)
    return float(np.abs(a - p).mean()) if len(a) else None


def rmse(actual: np.ndarray, pred: np.ndarray) -> float | None:
    a, p = _pair(actual, pred)
    return float(np.sqrt(((a - p) ** 2).mean())) if len(a) else None


def mase(actual: np.ndarray, pred: np.ndarray, naive_mae: float | None) -> float | None:
    """MAE scaled by the in-sample MAE of the weekly naive forecast (|y_t - y_t-7| on training
    data only). Below 1 beats repeating last week; undefined when that scale is zero."""
    err = mae(actual, pred)
    return float(err / naive_mae) if err is not None and naive_mae else None


def seasonal_naive_mae(history: np.ndarray, season: int = 7) -> float | None:
    """Mean |y_t - y_(t-season)| over a (series x days) training block, ignoring missing days."""
    if history.shape[-1] <= season:
        return None
    d = np.abs(history[..., season:] - history[..., :-season])
    d = d[np.isfinite(d)]
    return float(d.mean()) if d.size else None


def bias(actual: np.ndarray, pred: np.ndarray) -> float | None:
    """Signed: sum(predicted - actual) / sum(actual). Positive means over-forecasting."""
    a, p = _pair(actual, pred)
    total = a.sum()
    return float((p - a).sum() / total) if total > 0 else None


def coverage(actual: np.ndarray, lower: np.ndarray, upper: np.ndarray) -> float | None:
    keep = np.isfinite(actual) & np.isfinite(lower) & np.isfinite(upper)
    if not keep.any():
        return None
    a = actual[keep]
    return float(((a >= lower[keep]) & (a <= upper[keep])).mean())


def rounded(value: float | None, places: int = 4) -> float | None:
    return None if value is None else round(value, places)
