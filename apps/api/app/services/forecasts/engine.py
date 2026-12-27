import math
from datetime import date, timedelta
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import DailyMetric, Forecast, ModelRun, Store

MIN_ELIGIBLE_DAYS = 84
MIN_NONZERO_DAYS = 20


def compute_wape(actuals: list[float], preds: list[float]) -> float | None:
    denom = sum(actuals)
    if denom <= 0:
        return None
    return sum(abs(a - p) for a, p in zip(actuals, preds)) / denom


def compute_mae(actuals: list[float], preds: list[float]) -> float | None:
    if not actuals:
        return None
    return sum(abs(a - p) for a, p in zip(actuals, preds)) / len(actuals)


def compute_signed_bias(actuals: list[float], preds: list[float]) -> float | None:
    denom = sum(actuals)
    if denom <= 0:
        return None
    return sum(p - a for a, p in zip(actuals, preds)) / denom


def _quantile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    pos = (len(sorted_vals) - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] * (hi - pos) + sorted_vals[hi] * (pos - lo)


def _seasonal_naive_predict(history: list[tuple[date, float]], target_date: date) -> float:
    by_date = dict(history)
    prior_week = target_date - timedelta(days=7)
    if prior_week in by_date:
        return max(0.0, by_date[prior_week])
    same_weekday = [val for d, val in history if d.weekday() == target_date.weekday()]
    if same_weekday:
        return max(0.0, same_weekday[-1])
    if history:
        recent = [val for _, val in history[-7:]]
        return max(0.0, sum(recent) / len(recent))
    return 0.0


def _lagged_ridge_or_weighted_predict(
    history: list[tuple[date, float]],
    target_date: date,
) -> float:
    """Point-in-time lagged seasonal + trailing-mean blend (no future leakage)."""
    by_date = dict(history)
    lag_1 = by_date.get(target_date - timedelta(days=1))
    lag_7 = by_date.get(target_date - timedelta(days=7))
    lag_14 = by_date.get(target_date - timedelta(days=14))
    lag_28 = by_date.get(target_date - timedelta(days=28))

    recent_7 = [val for d, val in history if 1 <= (target_date - d).days <= 7]
    mean_7 = sum(recent_7) / len(recent_7) if recent_7 else 0.0

    weighted_sum = 0.0
    weight_total = 0.0
    for val, w in ((lag_7, 0.40), (lag_14, 0.20), (lag_28, 0.15), (lag_1, 0.10), (mean_7, 0.15)):
        if val is not None:
            weighted_sum += val * w
            weight_total += w
    if weight_total == 0:
        return 0.0
    return max(0.0, weighted_sum / weight_total)


def _complete_daily_series(
    db: Session, store: Store, rows: list[DailyMetric]
) -> list[tuple[date, float]]:
    """Build a gap-free daily units series for a scope.

    Category and SKU aggregates only have rows on days with sales. Within the store's
    covered date range a missing scope row means zero units sold, so fill those days with 0.
    The series starts at the scope's first sale (no pre-launch zeros) and ends at the
    store's last covered date (trailing zero-sales days are real observations).
    """
    if not rows:
        return []
    store_dates = set(
        db.execute(
            select(DailyMetric.date).where(
                DailyMetric.store_id == store.id,
                DailyMetric.data_version == store.data_version,
                DailyMetric.scope_type == "store",
                DailyMetric.scope_key == "all",
                DailyMetric.coverage_status == "complete",
            )
        )
        .scalars()
        .all()
    )
    units_by_date = {r.date: float(r.units) for r in rows}
    first = rows[0].date
    last = max(store_dates) if store_dates else rows[-1].date
    series: list[tuple[date, float]] = []
    cur = first
    while cur <= last:
        if cur in units_by_date:
            series.append((cur, units_by_date[cur]))
        elif cur in store_dates:
            series.append((cur, 0.0))
        # Dates the store has no complete coverage for stay missing, not zero.
        cur += timedelta(days=1)
    return series


def generate_forecast_run(
    db: Session,
    store: Store,
    horizon_days: int,
    scope_type: str = "store",
    scope_key: str = "all",
) -> ModelRun:
    if horizon_days not in (7, 14, 30):
        raise ValueError("Horizon must be 7, 14, or 30 days.")

    rows = (
        db.execute(
            select(DailyMetric)
            .where(
                DailyMetric.store_id == store.id,
                DailyMetric.data_version == store.data_version,
                DailyMetric.scope_type == scope_type,
                DailyMetric.scope_key == scope_key,
                DailyMetric.coverage_status == "complete",
            )
            .order_by(DailyMetric.date.asc())
        )
        .scalars()
        .all()
    )

    series = _complete_daily_series(db, store, rows)
    nonzero_days = sum(1 for _, u in series if u > 0)
    eligible = len(series) >= MIN_ELIGIBLE_DAYS and nonzero_days >= MIN_NONZERO_DAYS

    if not series:
        cutoff = date.today()
        run = ModelRun(
            workspace_id=store.workspace_id,
            store_id=store.id,
            task="demand_forecast",
            algorithm="insufficient_data",
            version="v1",
            cutoff_date=cutoff,
            data_version=store.data_version,
            metrics={
                "eligible": False,
                "observations": 0,
                "nonzero_days": 0,
                "horizon_days": horizon_days,
                "limitations": ["No complete daily observations available for this scope."],
            },
            status="succeeded",
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        return run

    cutoff = series[-1][0]
    limitations: list[str] = [
        "Stockout periods are not tracked; sold units may underestimate unconstrained demand."
    ]

    if eligible:
        algorithm = "lagged_seasonal_blend"
        # Walk-forward evaluation on trailing 28 days (or 20% of series)
        eval_len = min(28, max(7, len(series) // 5))
        split_idx = len(series) - eval_len
        actuals: list[float] = []
        preds: list[float] = []
        baseline_preds: list[float] = []
        residuals: list[float] = []

        for idx in range(split_idx, len(series)):
            hist = series[:idx]
            target_d, actual_val = series[idx]
            pred_val = _lagged_ridge_or_weighted_predict(hist, target_d)
            base_val = _seasonal_naive_predict(hist, target_d)
            actuals.append(actual_val)
            preds.append(pred_val)
            baseline_preds.append(base_val)
            residuals.append(actual_val - pred_val)

        wape = compute_wape(actuals, preds)
        baseline_wape = compute_wape(actuals, baseline_preds)
        mae = compute_mae(actuals, preds)
        bias = compute_signed_bias(actuals, preds)

        # Fallback to seasonal naive if challenger underperforms baseline
        if wape is not None and baseline_wape is not None and wape > baseline_wape:
            algorithm = "seasonal_naive"
            preds = baseline_preds
            residuals = [a - p for a, p in zip(actuals, preds)]
            wape = baseline_wape
            mae = compute_mae(actuals, preds)
            bias = compute_signed_bias(actuals, preds)
            limitations.append("Retained seasonal naive baseline because challenger did not beat baseline WAPE.")

        sorted_res = sorted(residuals)
        q_low = _quantile(sorted_res, 0.10)
        q_high = _quantile(sorted_res, 0.90)
        calibrated = len(residuals) >= 14
    else:
        algorithm = "seasonal_naive_fallback"
        wape = None
        baseline_wape = None
        mae = None
        bias = None
        q_low = 0.0
        q_high = 0.0
        calibrated = False
        limitations.append(
            f"Sparse history ({len(series)} days, {nonzero_days} nonzero; requires {MIN_ELIGIBLE_DAYS} days and {MIN_NONZERO_DAYS} nonzero days). Using seasonal naive fallback without calibrated 80% bands."
        )

    run = ModelRun(
        workspace_id=store.workspace_id,
        store_id=store.id,
        task="demand_forecast",
        algorithm=algorithm,
        version="v1",
        cutoff_date=cutoff,
        data_version=store.data_version,
        metrics={
            "eligible": eligible,
            "observations": len(series),
            "nonzero_days": nonzero_days,
            "horizon_days": horizon_days,
            "wape": round(wape, 4) if wape is not None else None,
            "baseline_wape": round(baseline_wape, 4) if baseline_wape is not None else None,
            "mae": round(mae, 4) if mae is not None else None,
            "signed_bias": round(bias, 4) if bias is not None else None,
            "calibrated_80_interval": calibrated,
            "limitations": limitations,
        },
        status="succeeded",
    )
    db.add(run)
    db.flush()

    # Recursive horizon prediction (using prior predictions for future lags)
    rolling_history = list(series)
    for step in range(1, horizon_days + 1):
        target_d = cutoff + timedelta(days=step)
        if algorithm == "lagged_seasonal_blend":
            point = _lagged_ridge_or_weighted_predict(rolling_history, target_d)
        else:
            point = _seasonal_naive_predict(rolling_history, target_d)
        point = round(max(0.0, point), 2)
        lower = round(max(0.0, point + q_low), 2) if calibrated else None
        upper = round(max(point, point + q_high), 2) if calibrated else None
        rolling_history.append((target_d, point))

        db.add(
            Forecast(
                workspace_id=store.workspace_id,
                store_id=store.id,
                run_id=run.id,
                scope_type=scope_type,
                scope_key=scope_key,
                forecast_date=target_d,
                point_units=point,
                lower_units=lower,
                upper_units=upper,
            )
        )

    # Also record empirical median fallback note if needed
    _ = median([u for _, u in series]) if series else 0.0
    db.commit()
    db.refresh(run)
    return run
