"""Anomaly scoring for one daily series (PRD 7.2). Pure numpy; no database access.

Baseline: robust same-weekday median/MAD over the last 12 weeks. Zero-MAD days use a minimum
scale (10% of the median, at least 1) so a flat history can't make every wiggle "infinite".

Challenger: Isolation Forest on lagged features (robust residual, recent variability, order-count
ratio, sales-mix deviation). Walk-forward: fitted only on earlier days, refit every 28 days, and
never trained on days the baseline already flags, so past anomalies don't teach it that anomalies
are normal.

Alerts need statistical evidence AND absolute materiality; the detector mode is frozen in
config.DETECTOR from the offline benchmark (ml/reports/anomaly_benchmark.md).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np

from app.ml import config


@dataclass
class DayScores:
    expected: np.ndarray  # same-weekday median (NaN if too few samples)
    scale: np.ndarray
    z: np.ndarray  # robust z-score (NaN if too few samples)
    samples: np.ndarray  # same-weekday days used
    mad: np.ndarray
    expected_orders: np.ndarray
    iforest_flag: np.ndarray  # bool
    iforest_score: np.ndarray  # higher = more anomalous, NaN if not scored


def robust_baseline(
    dates: list[date], values: np.ndarray, orders: np.ndarray
) -> tuple[np.ndarray, ...]:
    n = len(dates)
    expected, scale, z, mad_out, exp_orders = (np.full(n, np.nan) for _ in range(5))
    samples = np.zeros(n, dtype=int)
    ordinals = np.array([d.toordinal() for d in dates])
    weekdays = np.array([d.weekday() for d in dates])
    logv = np.log1p(np.clip(values, 0, None))
    for i in range(n):
        lookback = (ordinals < ordinals[i]) & (ordinals >= ordinals[i] - config.ANOMALY_LOOKBACK_DAYS)
        window = lookback & (weekdays == weekdays[i])
        recent = lookback & (ordinals >= ordinals[i] - config.LEVEL_RECENT_DAYS)
        # Recent level vs the whole lookback (log ratio), from all weekdays; 0 if too little data.
        shift = 0.0
        if config.ANOMALY_LEVEL_ADJUST and recent.sum() >= 7:
            shift = float(np.median(logv[recent]) - np.median(logv[lookback]))
        hist = values[window]
        samples[i] = len(hist)
        if len(hist) < config.ANOMALY_MIN_SAMPLES:
            continue
        med = float(np.median(hist)) * float(np.exp(shift))
        mad = float(np.median(np.abs(hist - np.median(hist))))
        expected[i], mad_out[i] = med, mad
        if config.ANOMALY_LOG_SCALE:
            lh = logv[window]
            lmed = float(np.median(lh)) + shift
            s = max(1.4826 * float(np.median(np.abs(lh - np.median(lh)))), config.MIN_LOG_SCALE)
            z[i] = (logv[i] - lmed) / s
        else:
            s = max(1.4826 * mad * float(np.exp(shift)), abs(med) * config.MIN_RELATIVE_SCALE, 1.0)
            z[i] = (values[i] - med) / s
        scale[i] = s
        exp_orders[i] = float(np.median(orders[window]))
    return expected, scale, z, samples, mad_out, exp_orders


def _rolling_cv(values: np.ndarray) -> np.ndarray:
    """Coefficient of variation of the 7 days before each day (lagged: excludes the day)."""
    out = np.full(len(values), np.nan)
    for i in range(7, len(values)):
        w = values[i - 7 : i]
        m = w.mean()
        out[i] = w.std() / m if m > 0 else 0.0
    return out


def _lagged_median(values: np.ndarray, days: int) -> np.ndarray:
    out = np.full(len(values), np.nan)
    for i in range(1, len(values)):
        out[i] = np.median(values[max(0, i - days) : i])
    return out


def iforest_features(
    z: np.ndarray, values: np.ndarray, orders: np.ndarray, exp_orders: np.ndarray, mix: np.ndarray
) -> np.ndarray:
    with np.errstate(invalid="ignore", divide="ignore"):
        order_ratio = np.where(exp_orders > 0, orders / exp_orders, np.nan)
    mix_dev = mix - _lagged_median(mix, 28)
    return np.column_stack([z, _rolling_cv(values), order_ratio, mix_dev])


def walk_forward_iforest(X: np.ndarray, exclude: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Score each day with a forest fitted only on earlier, usable, non-excluded days."""
    n = len(X)
    flag = np.zeros(n, dtype=bool)
    score = np.full(n, np.nan)
    usable = np.isfinite(X).all(axis=1)
    block_start = config.IFOREST_MIN_TRAIN
    while block_start < n:
        block_end = min(n, block_start + config.IFOREST_REFIT_DAYS)
        train = usable[:block_start] & ~exclude[:block_start]
        target = np.arange(block_start, block_end)[usable[block_start:block_end]]
        if train.sum() >= config.IFOREST_MIN_TRAIN // 2 and len(target):
            from sklearn.ensemble import IsolationForest  # challenger only: optional `bench` extra

            forest = IsolationForest(**config.IFOREST_PARAMS).fit(X[:block_start][train])
            score[target] = -forest.score_samples(X[target])
            flag[target] = forest.predict(X[target]) == -1
        block_start = block_end
    return flag, score


def score_series(
    dates: list[date],
    values: np.ndarray,
    orders: np.ndarray,
    mix: np.ndarray,
    with_forest: bool = True,
) -> DayScores:
    expected, scale, z, samples, mad, exp_orders = robust_baseline(dates, values, orders)
    if not with_forest:
        n = len(values)
        return DayScores(expected, scale, z, samples, mad, exp_orders, np.zeros(n, bool), np.full(n, np.nan))
    X = iforest_features(z, values, orders, exp_orders, mix)
    already_extreme = np.nan_to_num(np.abs(z), nan=0.0) >= config.ROBUST_Z_ALERT
    flag, score = walk_forward_iforest(X, exclude=already_extreme)
    return DayScores(expected, scale, z, samples, mad, exp_orders, flag, score)


def material(metric: str, observed: np.ndarray, expected: np.ndarray) -> np.ndarray:
    rule = config.MATERIALITY[metric]
    gap = np.abs(observed - expected)
    return np.nan_to_num(gap, nan=0.0) >= np.maximum(rule["absolute"], rule["relative"] * np.abs(np.nan_to_num(expected)))


def decide(metric: str, observed: np.ndarray, s: DayScores, detector: str = config.DETECTOR):
    """Alert mask and the rule that fired, per day."""
    absz = np.nan_to_num(np.abs(s.z), nan=0.0)
    enough_volume = np.nan_to_num(s.expected_orders, nan=0.0) >= config.LOW_VOLUME_ORDERS
    is_material = material(metric, observed, s.expected) & np.isfinite(s.z) & enough_volume
    by_baseline = absz >= config.ROBUST_Z_ALERT
    by_forest = s.iforest_flag & (absz >= config.ROBUST_Z_SUPPORT)
    if detector == "baseline":
        fired = by_baseline
    elif detector == "iforest":
        fired = s.iforest_flag
    elif detector == "combined":
        fired = by_baseline | by_forest
    else:
        raise ValueError(f"Unknown detector {detector!r}")
    alert = is_material & fired
    rule = np.where(
        by_baseline, "same_weekday_median_mad", np.where(s.iforest_flag, "isolation_forest", "")
    )
    return alert, rule


def severity(observed: float, expected: float, samples: int) -> str:
    if samples < config.SEVERITY_MIN_SAMPLES or expected <= 0:
        return "low"
    move = abs(observed / expected - 1)
    if move >= config.SEVERITY_DEVIATION["high"]:
        return "high"
    return "medium" if move >= config.SEVERITY_DEVIATION["medium"] else "low"


@dataclass
class ScopeSeries:
    scope_type: str
    scope_key: str
    dates: list[date]
    net_sales: np.ndarray
    units: np.ndarray
    orders: np.ndarray
    mix: np.ndarray  # store: concentration of category sales; category: share of store sales


def build_scopes(
    dates: list[date],
    store: tuple[np.ndarray, np.ndarray, np.ndarray],
    categories: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]],
) -> list[ScopeSeries]:
    """Store and category series on the store's complete dates. Inputs are (net_sales, units,
    orders) arrays aligned to `dates`; a category's missing day must already be 0."""
    s_sales, s_units, s_orders = store
    with np.errstate(invalid="ignore", divide="ignore"):
        shares = {
            k: np.where(s_sales > 0, np.clip(v[0], 0, None) / s_sales, 0.0) for k, v in categories.items()
        }
    concentration = sum((sh**2 for sh in shares.values()), np.zeros(len(dates)))
    out = [ScopeSeries("store", "all", dates, s_sales, s_units, s_orders, concentration)]
    for key, (sales, units, orders) in sorted(categories.items()):
        out.append(ScopeSeries("category", key, dates, sales, units, orders, shares[key]))
    return out


METRICS = ("net_sales_minor", "units")


def detect_scope(scope: ScopeSeries, detector: str = config.DETECTOR):
    """Yields (metric, index, DayScores, rule) for every alert-worthy day of one scope."""
    for metric in METRICS:
        values = scope.net_sales if metric == "net_sales_minor" else scope.units
        scores = score_series(
            scope.dates, values, scope.orders, scope.mix, with_forest=detector != "baseline"
        )
        alert, rule = decide(metric, values, scores, detector)
        for i in np.flatnonzero(alert):
            yield metric, int(i), scores, str(rule[i])
