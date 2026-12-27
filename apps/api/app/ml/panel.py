"""Daily series on a shared calendar, and point-in-time features.

A Panel holds every series of a store (store total, categories, SKUs) as rows of one matrix whose
columns are consecutive calendar days. NaN means "not observed": before a series' first sale, or a
day the store has no complete data for. A confirmed zero-sales day is 0, never NaN (PRD 6.1.5).

Leakage rule (PRD 7.1): features for column t are computed from columns < t only. Every function
here takes a matrix and a column index and never reads at or beyond that index.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np

from app.ml import config

SCOPE_LEVEL = {"store": 0, "category": 1, "sku": 2}


@dataclass
class Panel:
    start: date
    keys: list[tuple[str, str]]  # (scope_type, scope_key) per row
    values: np.ndarray  # (series, days) float64, NaN = not observed

    @property
    def n_days(self) -> int:
        return self.values.shape[1]

    def date_at(self, col: int) -> date:
        return self.start + timedelta(days=col)

    def levels(self, rows: np.ndarray | None = None) -> np.ndarray:
        idx = range(len(self.keys)) if rows is None else rows
        return np.array([SCOPE_LEVEL[self.keys[i][0]] for i in idx], dtype=np.float64)

    def row_of(self, scope_type: str, scope_key: str) -> int | None:
        try:
            return self.keys.index((scope_type, scope_key))
        except ValueError:
            return None


def build_panel(series: dict[tuple[str, str], list[tuple[date, float]]]) -> Panel | None:
    """Series are already complete (zero-filled on covered days, gaps where uncovered)."""
    series = {k: v for k, v in series.items() if v}
    if not series:
        return None
    start = min(points[0][0] for points in series.values())
    end = max(points[-1][0] for points in series.values())
    n_days = (end - start).days + 1
    keys = sorted(series, key=lambda k: (SCOPE_LEVEL[k[0]], k[1]))
    values = np.full((len(keys), n_days), np.nan)
    for row, key in enumerate(keys):
        for d, v in series[key]:
            values[row, (d - start).days] = v
    return Panel(start=start, keys=keys, values=values)


def observed_stats(values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per row: number of observed days and number of nonzero observed days."""
    finite = np.isfinite(values)
    return finite.sum(axis=1), (finite & (values > 0)).sum(axis=1)


def eligible_rows(panel: Panel, upto: int | None = None) -> np.ndarray:
    """PRD 7.1 eligibility: >= 84 complete observations and >= 20 nonzero days, before `upto`."""
    obs, nonzero = observed_stats(panel.values[:, :upto])
    return (obs >= config.MIN_ELIGIBLE_DAYS) & (nonzero >= config.MIN_NONZERO_DAYS)


def _window(V: np.ndarray, t: int, width: int) -> np.ndarray:
    return V[:, max(0, t - width) : t]


def _mean_std_count(w: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    finite = np.isfinite(w)
    count = finite.sum(axis=1)
    filled = np.where(finite, w, 0.0)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = filled.sum(axis=1) / count
        var = np.where(finite, (w - mean[:, None]) ** 2, 0.0).sum(axis=1) / count
    mean[count == 0] = np.nan
    return mean, np.sqrt(var), count


def _lag(V: np.ndarray, t: int, k: int) -> np.ndarray:
    return V[:, t - k] if t - k >= 0 else np.full(V.shape[0], np.nan)


def features_at(
    V: np.ndarray, t: int, day: date, levels: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Features to predict column t from columns < t. Returns (X, scale, valid).

    Values are expressed relative to scale = trailing 28-day mean + 1, so one pooled model serves
    series of very different volume; predictions are multiplied back by the same scale.
    """
    mean7, std7, _ = _mean_std_count(_window(V, t, 7))
    mean28, std28, count28 = _mean_std_count(_window(V, t, 28))
    w28 = _window(V, t, 28)
    with np.errstate(invalid="ignore", divide="ignore"):
        nonzero_frac = (np.where(np.isfinite(w28), w28 > 0, False)).sum(axis=1) / count28
    scale = np.nan_to_num(mean28, nan=0.0) + 1.0
    n = V.shape[0]
    X = np.column_stack(
        [
            _lag(V, t, 1) / scale,
            _lag(V, t, 7) / scale,
            _lag(V, t, 14) / scale,
            _lag(V, t, 28) / scale,
            mean7 / scale,
            mean28 / scale,
            std7 / scale,
            std28 / scale,
            nonzero_frac,
            np.log1p(np.nan_to_num(mean28, nan=0.0)),
            np.full(n, float(day.weekday())),
            np.full(n, float(day.month)),
            levels,
        ]
    )
    valid = (count28 >= 14) & (t >= config.MIN_HISTORY)
    return X, scale, valid


@dataclass
class TrainingRows:
    X: np.ndarray
    y: np.ndarray  # target / scale
    weight: np.ndarray  # scale, so the loss tracks absolute units across series
    col: np.ndarray  # target column, to cut training at a forecast origin
    row: np.ndarray  # panel row


def training_rows(panel: Panel, rows: np.ndarray) -> TrainingRows:
    """Every (series, day) example with enough history, built once and reused for every origin:
    features at t only use actuals before t, so a row is valid for any origin after t."""
    V = panel.values[rows]
    levels = panel.levels(rows)
    parts: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = []
    for t in range(config.MIN_HISTORY, panel.n_days):
        X, scale, valid = features_at(V, t, panel.date_at(t), levels)
        y = V[:, t]
        keep = valid & np.isfinite(y)
        if keep.any():
            parts.append((X[keep], y[keep] / scale[keep], scale[keep], np.full(keep.sum(), t), rows[keep]))
    if not parts:
        empty = np.empty((0, len(config.FEATURE_NAMES)))
        return TrainingRows(empty, np.empty(0), np.empty(0), np.empty(0, int), np.empty(0, int))
    X, y, w, c, r = (np.concatenate(p) for p in zip(*parts))
    return TrainingRows(X, y, w, c.astype(int), r.astype(int))
