"""Model selection for one store: chronological backtest, calibration and the promotion gate.

Protocol (PRD 7.1 / 7.4):
- The latest 20% of dates (at least 28) is the locked test. Nothing in it is used for fitting,
  tuning or calibration.
- Validation: expanding-window origins every 7 days over the 28 days before the test. Interval
  quantiles come from validation residuals only, then coverage is measured on the test.
- Test: origins every 7 days inside the test window, each forecasting up to 30 days ahead with a
  model trained only on data before that origin (walk-forward deployment simulation).
- Every candidate is scored on identical series and origins. The challenger is promoted per scope
  level (store / category / SKU portfolio) only if it beats the strongest baseline's WAPE by >= 10%
  with |bias| <= 10%; otherwise the strongest baseline is kept. Never per individual SKU.
"""

from __future__ import annotations

import math
import platform
import resource
import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import xgboost

from app.ml import config
from app.ml.forecasters import BASELINES, PooledXGB, fit_xgb
from app.ml.metrics import bias, coverage, mae, mase, rmse, rounded, seasonal_naive_mae, wape
from app.ml.panel import SCOPE_LEVEL, Panel, eligible_rows, features_at, training_rows

LEVEL_NAME = {v: k for k, v in SCOPE_LEVEL.items()}
CHALLENGER = PooledXGB.name


def bucket_label(lo: int, hi: int) -> str:
    return f"{lo}-{hi}"


def bucket_of(step: int) -> str:
    for lo, hi in config.HORIZON_BUCKETS:
        if lo <= step <= hi:
            return bucket_label(lo, hi)
    return bucket_label(*config.HORIZON_BUCKETS[-1])


@dataclass
class Split:
    test_start: int
    validation_origins: list[int]
    test_origins: list[int]


def make_split(n_days: int) -> Split:
    test_days = max(config.MIN_TEST_DAYS, math.ceil(config.TEST_FRACTION * n_days))
    test_start = n_days - test_days
    validation = [
        o for o in range(test_start - config.VALIDATION_DAYS, test_start, config.ORIGIN_STEP_DAYS)
        if o > config.MIN_HISTORY
    ]
    test = list(range(test_start, n_days, config.ORIGIN_STEP_DAYS))
    return Split(test_start, validation, test)


@dataclass
class Backtest:
    """Flat records, one per (origin, series, horizon step)."""

    fold: list[np.ndarray] = field(default_factory=list)  # 0 validation, 1 test
    row: list[np.ndarray] = field(default_factory=list)
    level: list[np.ndarray] = field(default_factory=list)
    step: list[np.ndarray] = field(default_factory=list)
    scale: list[np.ndarray] = field(default_factory=list)
    actual: list[np.ndarray] = field(default_factory=list)
    preds: dict[str, list[np.ndarray]] = field(default_factory=dict)

    def add(self, fold: int, rows, levels, scale, actual, preds: dict[str, np.ndarray]) -> None:
        horizon = actual.shape[1]
        reps = (len(rows), horizon)
        self.fold.append(np.full(reps, fold).ravel())
        self.row.append(np.repeat(rows, horizon))
        self.level.append(np.repeat(levels, horizon))
        self.step.append(np.tile(np.arange(1, horizon + 1), len(rows)))
        self.scale.append(np.repeat(scale, horizon))
        self.actual.append(actual.ravel())
        for name, p in preds.items():
            self.preds.setdefault(name, []).append(p.ravel())

    def arrays(self) -> dict[str, Any]:
        cat = lambda parts: np.concatenate(parts) if parts else np.empty(0)
        out = {k: cat(getattr(self, k)) for k in ("fold", "row", "level", "step", "scale", "actual")}
        out["preds"] = {k: cat(v) for k, v in self.preds.items()}
        return out


def _evaluable(panel: Panel, rows: np.ndarray, origin: int) -> np.ndarray:
    """Series with enough history at this origin to be forecast by every candidate."""
    hist = panel.values[rows, :origin]
    observed = np.isfinite(hist).sum(axis=1)
    recent = np.isfinite(hist[:, -28:]).sum(axis=1)
    return rows[(observed >= 2 * config.MIN_HISTORY) & (recent >= 14)]


def _quantiles(residuals: np.ndarray) -> list[float] | None:
    residuals = residuals[np.isfinite(residuals)]
    if len(residuals) < config.MIN_CALIBRATION_RESIDUALS:
        return None
    lo, hi = np.quantile(residuals, config.INTERVAL_QUANTILES)
    return [float(lo), float(hi)]


def _quantile_table(resid: np.ndarray, step: np.ndarray) -> dict[str, list[float]] | None:
    """Normalized residual quantiles per horizon bucket, falling back to all steps pooled."""
    pooled = _quantiles(resid)
    if pooled is None:
        return None
    table = {}
    for lo, hi in config.HORIZON_BUCKETS:
        q = _quantiles(resid[(step >= lo) & (step <= hi)])
        table[bucket_label(lo, hi)] = q or pooled
    return table


def interval(pred: np.ndarray, scale: np.ndarray, step: np.ndarray, table) -> tuple[np.ndarray, np.ndarray]:
    lo_q = np.array([table[bucket_of(int(s))][0] for s in step])
    hi_q = np.array([table[bucket_of(int(s))][1] for s in step])
    lower = np.clip(pred + lo_q * scale, 0, None)
    upper = np.maximum(pred + hi_q * scale, pred)
    return np.minimum(lower, pred), upper


def _summary(actual, pred, step, lower=None, upper=None, naive_mae=None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "wape": rounded(wape(actual, pred)),
        "mae": rounded(mae(actual, pred)),
        "rmse": rounded(rmse(actual, pred)),
        "mase": rounded(mase(actual, pred, naive_mae)),
        "bias": rounded(bias(actual, pred)),
        "points": int(np.isfinite(actual).sum()),
    }
    if lower is not None:
        out["coverage"] = rounded(coverage(actual, lower, upper))
    by_h = {}
    for lo, hi in config.HORIZON_BUCKETS:
        m = (step >= lo) & (step <= hi)
        if m.any():
            entry = {"wape": rounded(wape(actual[m], pred[m])), "points": int(np.isfinite(actual[m]).sum())}
            if lower is not None:
                entry["coverage"] = rounded(coverage(actual[m], lower[m], upper[m]))
            by_h[bucket_label(lo, hi)] = entry
    out["by_horizon"] = by_h
    return out


@dataclass
class Selection:
    report: dict[str, Any]
    final_model: xgboost.Booster | None

    def level(self, scope_type: str) -> dict[str, Any] | None:
        return self.report["levels"].get(scope_type)


def _peak_rss_mb() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(peak / (1024 * 1024 if platform.system() == "Darwin" else 1024), 1)


def select_models(panel: Panel) -> Selection | None:
    """Backtest every candidate on the store's eligible portfolio and pick a champion per level."""
    started = time.perf_counter()
    eligible = np.flatnonzero(eligible_rows(panel))
    if len(eligible) == 0:
        return None
    volume = np.nansum(panel.values[eligible], axis=1)
    portfolio = eligible[np.argsort(-volume, kind="stable")][: config.MAX_PORTFOLIO_SERIES]
    excluded = len(eligible) - len(portfolio)

    split = make_split(panel.n_days)
    train = training_rows(panel, portfolio)
    bt = Backtest()
    trainings = 0
    used_origins: dict[str, list[str]] = {"validation": [], "test": []}
    for fold, origins in ((0, split.validation_origins), (1, split.test_origins)):
        for origin in origins:
            end = split.test_start if fold == 0 else panel.n_days
            horizon = min(config.MAX_HORIZON, end - origin)
            rows = _evaluable(panel, portfolio, origin)
            if horizon <= 0 or len(rows) == 0:
                continue
            model = fit_xgb(train, train.col < origin)
            trainings += 1
            if model is None:  # not enough training data: skip the origin for every candidate
                continue
            candidates = (*BASELINES, PooledXGB(model))
            preds = {c.name: c.forecast(panel, rows, origin, horizon) for c in candidates}
            _, scale, _ = features_at(panel.values[rows], origin, panel.date_at(origin), panel.levels(rows))
            actual = panel.values[rows, origin : origin + horizon]
            bt.add(fold, rows, panel.levels(rows), scale, actual, preds)
            used_origins["validation" if fold == 0 else "test"].append(panel.date_at(origin).isoformat())

    data = bt.arrays()
    levels_report: dict[str, Any] = {}
    series_report: dict[str, Any] = {}
    promote_any = False
    if len(data["actual"]):
        for level_code in sorted(set(data["level"].astype(int))):
            entry, per_series = _evaluate_level(panel, data, level_code, split.test_start)
            levels_report[LEVEL_NAME[level_code]] = entry
            series_report.update(per_series)
            promote_any |= entry["champion"] == CHALLENGER

    final_model = fit_xgb(train) if promote_any else None
    report = {
        "pipeline_version": config.PIPELINE_VERSION,
        "feature_version": config.FEATURE_VERSION,
        "features": list(config.FEATURE_NAMES),
        "params": {**config.XGB_PARAMS, "num_boost_round": config.XGB_ROUNDS},
        "seed": config.SEED,
        "gate": {
            "min_relative_wape_gain": config.GATE_MIN_RELATIVE_WAPE_GAIN,
            "max_abs_bias": config.GATE_MAX_ABS_BIAS,
            "coverage_accept": list(config.COVERAGE_ACCEPT),
        },
        "environment": {
            "python": platform.python_version(),
            "xgboost": xgboost.__version__,
            "numpy": np.__version__,
        },
        "split": {
            "first_date": panel.start.isoformat(),
            "last_date": panel.date_at(panel.n_days - 1).isoformat(),
            "days": panel.n_days,
            "test_start": panel.date_at(split.test_start).isoformat(),
            "validation_origins": used_origins["validation"],
            "test_origins": used_origins["test"],
        },
        "portfolio": {
            "eligible_series": len(eligible),
            "evaluated_series": len(portfolio),
            "excluded_by_cap": int(excluded),
        },
        "levels": levels_report,
        "series": series_report,
        "runtime": {
            "seconds": round(time.perf_counter() - started, 2),
            "model_fits": trainings + (1 if final_model is not None else 0),
            "training_rows": len(train.y),
            "peak_rss_mb": _peak_rss_mb(),
        },
    }
    return Selection(report=report, final_model=final_model)


def _evaluate_level(panel: Panel, d: dict[str, Any], level_code: int, test_start: int) -> tuple[dict, dict]:
    at_level = d["level"] == level_code
    level_rows = np.array(sorted(set(d["row"][at_level].tolist())))
    naive_mae = seasonal_naive_mae(panel.values[level_rows, :test_start])  # training data only
    val = at_level & (d["fold"] == 0)
    test = at_level & (d["fold"] == 1)
    names = list(d["preds"])

    def resid(name: str, mask: np.ndarray) -> np.ndarray:
        return (d["actual"][mask] - d["preds"][name][mask]) / d["scale"][mask]

    calib = {n: _quantile_table(resid(n, val), d["step"][val]) for n in names}
    candidates: dict[str, Any] = {}
    for n in names:
        a, p, s = d["actual"][test], d["preds"][n][test], d["step"][test]
        if calib[n] is not None:
            lo, hi = interval(p, d["scale"][test], s, calib[n])
            candidates[n] = _summary(a, p, s, lo, hi, naive_mae=naive_mae)
        else:
            candidates[n] = _summary(a, p, s, naive_mae=naive_mae)
        candidates[n]["by_volume"] = _by_volume(panel, d, test, n)

    baselines = {b.name: candidates[b.name]["wape"] for b in BASELINES if candidates[b.name]["wape"] is not None}
    strongest = min(baselines, key=baselines.get) if baselines else "seasonal_naive"
    chal = candidates.get(CHALLENGER, {})
    base_wape = baselines.get(strongest)
    reasons = []
    if chal.get("wape") is None or base_wape is None:
        reasons.append("No test actuals to compare on.")
    else:
        gain = 1 - chal["wape"] / base_wape if base_wape > 0 else 0.0
        if gain < config.GATE_MIN_RELATIVE_WAPE_GAIN:
            reasons.append(f"WAPE gain {gain:.1%} < required {config.GATE_MIN_RELATIVE_WAPE_GAIN:.0%}.")
        if chal.get("bias") is None or abs(chal["bias"]) > config.GATE_MAX_ABS_BIAS:
            reasons.append(f"|bias| {abs(chal.get('bias') or 0):.1%} > {config.GATE_MAX_ABS_BIAS:.0%}.")
    promoted = not reasons
    champion = CHALLENGER if promoted else strongest

    cov = candidates[champion].get("coverage")
    lo_ok, hi_ok = config.COVERAGE_ACCEPT
    calibrated = calib[champion] is not None and cov is not None and lo_ok <= cov <= hi_ok
    # Deployment bands use every backtest residual (validation + test) once the method is verified.
    both = at_level & np.isin(d["fold"], (0, 1))
    final_table = _quantile_table(resid(champion, both), d["step"][both]) if calibrated else None

    entry = {
        "series": len(set(d["row"][at_level].tolist())),
        "candidates": candidates,
        "strongest_baseline": strongest,
        "champion": champion,
        "promoted": promoted,
        "gate_reasons": reasons or ["Passed: WAPE and bias gates met."],
        "calibrated": calibrated,
        "test_coverage": cov,
        "quantiles": final_table,
    }

    per_series = {}
    for r in sorted(set(d["row"][test].tolist())):
        m = test & (d["row"] == r)
        a, s = d["actual"][m], d["step"][m]
        p = d["preds"][champion][m]
        row = {
            "champion_wape": rounded(wape(a, p)),
            "baseline_wape": rounded(wape(a, d["preds"][strongest][m])),
            "mae": rounded(mae(a, p)),
            "bias": rounded(bias(a, p)),
            "points": int(np.isfinite(a).sum()),
        }
        if calib[champion] is not None:
            lo, hi = interval(p, d["scale"][m], s, calib[champion])
            row["coverage"] = rounded(coverage(a, lo, hi))
        scope_type, scope_key = panel.keys[r]
        per_series[f"{scope_type}|{scope_key}"] = row
    return entry, per_series


def _by_volume(panel: Panel, d: dict[str, Any], mask: np.ndarray, name: str) -> dict[str, Any]:
    """High vs low volume segment (split at the median series mean), for per-segment reporting."""
    rows = np.array(sorted(set(d["row"][mask].tolist())))
    if len(rows) < 2:
        return {}
    means = np.nanmean(panel.values[rows], axis=1)
    high = set(rows[means >= np.median(means)].tolist())
    out = {}
    for label, members in (("high", high), ("low", set(rows.tolist()) - high)):
        m = mask & np.isin(d["row"], list(members))
        out[label] = {
            "series": len(members),
            "wape": rounded(wape(d["actual"][m], d["preds"][name][m])),
            "bias": rounded(bias(d["actual"][m], d["preds"][name][m])),
        }
    return out
