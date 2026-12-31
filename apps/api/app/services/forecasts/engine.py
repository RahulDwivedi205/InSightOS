"""Demand forecasts (FR-04, PRD 7.1): load a store's series, select models, forecast one scope.

Model selection (backtest + gate + calibration, see app.ml.selection) runs once per store and data
version and is stored as a `forecast_selection` model run with its full evaluation report and the
promoted model's checksummed artifact. Each forecast request then reuses it, so refits happen when
the data changes, not on every request.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ml import config
from app.ml.artifacts import artifact_key, load_model, save_model
from app.ml.forecasters import BASELINES, PooledXGB, SeasonalNaive
from app.ml.panel import Panel, build_panel, eligible_rows, features_at, observed_stats
from app.ml.selection import CHALLENGER, interval, select_models
from app.models import DailyMetric, Forecast, ModelRun, Product, Store

SELECTION_TASK = "forecast_selection"
STOCKOUT_NOTE = "Stockout periods are not tracked; sold units may underestimate unconstrained demand."
BASELINE_LABELS = {
    "last_value": "repeating yesterday",
    "seasonal_naive": "repeating last week",
    "mean_7": "the 7-day average",
    "seasonal_mean_4": "the same weekday's 4-week average",
    "ets_weekly": "exponential smoothing with a weekly pattern",
}


def load_store_series(db: Session, store: Store) -> dict[tuple[str, str], list[tuple[date, float]]]:
    """Every daily units series of the store (store total, categories, SKUs), complete-filled.

    Scope aggregates only have rows on days with sales. Within the store's covered dates a missing
    row means zero units sold, so those days are 0. A series starts at its first sale (no
    pre-launch zeros) and ends at the store's last covered date. Days the store has no complete
    data for stay missing, never zero.
    """
    rows = db.execute(
        select(DailyMetric.scope_type, DailyMetric.scope_key, DailyMetric.date, DailyMetric.units)
        .where(
            DailyMetric.store_id == store.id,
            DailyMetric.data_version == store.data_version,
            DailyMetric.coverage_status == "complete",
            DailyMetric.scope_type.in_(("store", "category", "sku")),
        )
        .order_by(DailyMetric.date.asc())
    ).all()
    by_key: dict[tuple[str, str], dict[date, float]] = defaultdict(dict)
    for scope_type, scope_key, d, units in rows:
        by_key[(scope_type, scope_key)][d] = float(units)
    store_dates = sorted(by_key.get(("store", "all"), {}))
    if not store_dates:
        return {}
    covered = set(store_dates)
    last = store_dates[-1]
    out: dict[tuple[str, str], list[tuple[date, float]]] = {}
    for key, values in by_key.items():
        first = min(values)
        series = []
        cur = first
        while cur <= last:
            if cur in values:
                series.append((cur, values[cur]))
            elif cur in covered:
                series.append((cur, 0.0))
            cur += timedelta(days=1)
        out[key] = series
    return out


def get_or_create_selection(db: Session, store: Store, panel: Panel) -> ModelRun | None:
    existing = db.execute(
        select(ModelRun)
        .where(
            ModelRun.store_id == store.id,
            ModelRun.task == SELECTION_TASK,
            ModelRun.data_version == store.data_version,
            ModelRun.version == config.PIPELINE_VERSION,
            ModelRun.status == "succeeded",
        )
        .order_by(ModelRun.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    selection = select_models(panel)
    if selection is None:
        return None
    run = ModelRun(
        workspace_id=store.workspace_id,
        store_id=store.id,
        task=SELECTION_TASK,
        algorithm="model_selection",
        version=config.PIPELINE_VERSION,
        cutoff_date=panel.date_at(panel.n_days - 1),
        data_version=store.data_version,
        metrics={},
        status="succeeded",
    )
    db.add(run)
    db.flush()
    report = dict(selection.report)
    if selection.final_model is not None:
        key = artifact_key(store.workspace_id, store.id, run.id)
        report["artifact"] = {
            "key": key,
            "sha256": save_model(selection.final_model, key, db=db, workspace_id=store.workspace_id),
        }
        run.artifact_key = key
    run.metrics = report
    db.flush()
    return run


def _champion_forecast(
    db: Session, selection: ModelRun, panel: Panel, row: int, horizon: int, level: dict[str, Any]
) -> tuple[np.ndarray, np.ndarray | None, np.ndarray | None]:
    rows = np.array([row])
    origin = panel.n_days
    champion = level["champion"]
    if champion == CHALLENGER:
        artifact = selection.metrics["artifact"]
        forecaster = PooledXGB(load_model(artifact["key"], artifact["sha256"], db=db))
    else:
        forecaster = next(b for b in BASELINES if b.name == champion)
    point = forecaster.forecast(panel, rows, origin, horizon)[0]
    if not level.get("calibrated") or not level.get("quantiles"):
        return point, None, None
    _, scale, _ = features_at(panel.values[rows], origin, panel.date_at(origin), panel.levels(rows))
    steps = np.arange(1, horizon + 1)
    lower, upper = interval(point, np.repeat(scale, horizon), steps, level["quantiles"])
    return point, lower, upper


def _category_of(db: Session, store: Store, sku: str) -> str | None:
    return db.execute(
        select(Product.category).where(Product.store_id == store.id, Product.sku == sku)
    ).scalar_one_or_none()


def generate_forecast_run(
    db: Session,
    store: Store,
    horizon_days: int,
    scope_type: str = "store",
    scope_key: str = "all",
) -> ModelRun:
    if horizon_days not in config.HORIZONS:
        raise ValueError("Horizon must be 7, 14, or 30 days.")

    series_map = load_store_series(db, store)
    target = series_map.get((scope_type, scope_key), [])
    observations = len(target)
    nonzero = sum(1 for _, u in target if u > 0)
    metrics: dict[str, Any] = {
        "scope_type": scope_type,
        "scope_key": scope_key,
        "horizon_days": horizon_days,
        "observations": observations,
        "nonzero_days": nonzero,
        "eligible": False,
        "calibrated_80_interval": False,
        "pipeline_version": config.PIPELINE_VERSION,
        "limitations": [STOCKOUT_NOTE],
    }

    def finish(algorithm: str, cutoff: date, points=None, lower=None, upper=None, selection=None):
        run = ModelRun(
            workspace_id=store.workspace_id,
            store_id=store.id,
            task="demand_forecast",
            algorithm=algorithm,
            version=config.PIPELINE_VERSION,
            cutoff_date=cutoff,
            data_version=store.data_version,
            metrics=metrics,
            artifact_key=selection.artifact_key if selection is not None else None,
            status="succeeded",
        )
        db.add(run)
        db.flush()
        for h, value in enumerate([] if points is None else points, start=1):
            db.add(
                Forecast(
                    workspace_id=store.workspace_id,
                    store_id=store.id,
                    run_id=run.id,
                    scope_type=scope_type,
                    scope_key=scope_key,
                    forecast_date=cutoff + timedelta(days=h),
                    point_units=round(float(value), 2),
                    lower_units=None if lower is None else round(float(lower[h - 1]), 2),
                    upper_units=None if upper is None else round(float(upper[h - 1]), 2),
                )
            )
        db.commit()
        db.refresh(run)
        return run

    if observations < config.MIN_COLD_START_DAYS:
        metrics["limitations"].append(
            f"Insufficient data: {observations} complete days for this scope; at least "
            f"{config.MIN_COLD_START_DAYS} are needed before any forecast is shown."
        )
        cutoff = max((s[-1][0] for s in series_map.values()), default=date.today())
        return finish("insufficient_data", cutoff)

    panel = build_panel(series_map)
    assert panel is not None
    row = panel.row_of(scope_type, scope_key)
    cutoff = panel.date_at(panel.n_days - 1)
    eligible = eligible_rows(panel)

    if eligible[row]:
        metrics["eligible"] = True
        selection = get_or_create_selection(db, store, panel)
        level = (selection.metrics.get("levels") or {}).get(scope_type) if selection else None
        if selection is not None and level is not None:
            point, lower, upper = _champion_forecast(db, selection, panel, row, horizon_days, level)
            _describe_selection(metrics, selection, level, f"{scope_type}|{scope_key}")
            return finish(level["champion"], cutoff, point, lower, upper, selection)
        metrics["limitations"].append(
            "Not enough backtest history to evaluate models for this scope yet; using the "
            "seasonal naive baseline without an interval."
        )
        point = SeasonalNaive().forecast(panel, np.array([row]), panel.n_days, horizon_days)[0]
        return finish("seasonal_naive", cutoff, point)

    obs_all, nonzero_all = observed_stats(panel.values[[row]])
    sparse_note = (
        f"Sparse history ({int(obs_all[0])} days, {int(nonzero_all[0])} with sales; eligibility "
        f"needs {config.MIN_ELIGIBLE_DAYS} days and {config.MIN_NONZERO_DAYS} with sales)."
    )
    if scope_type == "sku":
        category = _category_of(db, store, scope_key)
        cat_row = panel.row_of("category", category) if category else None
        if cat_row is not None and eligible[cat_row]:
            selection = get_or_create_selection(db, store, panel)
            level = (selection.metrics.get("levels") or {}).get("category") if selection else None
            if selection is not None and level is not None:
                cat_point, _, _ = _champion_forecast(db, selection, panel, cat_row, horizon_days, level)
                recent = slice(max(0, panel.n_days - 28), panel.n_days)
                sku_units = float(np.nansum(panel.values[row, recent]))
                cat_units = float(np.nansum(panel.values[cat_row, recent]))
                share = sku_units / cat_units if cat_units > 0 else 0.0
                metrics["fallback"] = {
                    "category": category,
                    "category_algorithm": level["champion"],
                    "sku_share_28d": round(share, 4),
                }
                metrics["limitations"].append(
                    f"{sparse_note} Showing the '{category}' category forecast scaled by this SKU's "
                    f"{share:.1%} share of category units over the last 28 days. No interval is "
                    "claimed for this fallback."
                )
                return finish("category_share_fallback", cutoff, cat_point * share, selection=selection)

    metrics["limitations"].append(f"{sparse_note} Using the seasonal naive fallback with no interval.")
    point = SeasonalNaive().forecast(panel, np.array([row]), panel.n_days, horizon_days)[0]
    return finish("seasonal_naive_fallback", cutoff, point)


def _describe_selection(metrics: dict, selection: ModelRun, level: dict, series_key: str) -> None:
    report = selection.metrics
    strongest = level["strongest_baseline"]
    per_series = (report.get("series") or {}).get(series_key)
    candidates = level["candidates"]
    if per_series is not None:
        metrics.update(
            wape=per_series["champion_wape"],
            baseline_wape=per_series["baseline_wape"],
            mae=per_series["mae"],
            signed_bias=per_series["bias"],
            interval_coverage=per_series.get("coverage"),
        )
    else:  # evaluated at portfolio level only (e.g. not enough history at early origins)
        champ = candidates[level["champion"]]
        metrics.update(
            wape=champ["wape"],
            baseline_wape=candidates[strongest]["wape"],
            mae=champ["mae"],
            signed_bias=champ["bias"],
            interval_coverage=champ.get("coverage"),
        )
    metrics.update(
        calibrated_80_interval=bool(level["calibrated"]),
        strongest_baseline=strongest,
        strongest_baseline_label=BASELINE_LABELS.get(strongest, strongest),
        promoted=level["promoted"],
        selection_run_id=str(selection.id),
        benchmark={
            "portfolio": f"{level['series']} eligible {series_key.split('|')[0]} series",
            "test_start": report["split"]["test_start"],
            "champion": level["champion"],
            "champion_wape": candidates[level["champion"]]["wape"],
            "strongest_baseline": strongest,
            "strongest_baseline_wape": candidates[strongest]["wape"],
            "test_coverage": level.get("test_coverage"),
            "gate": level["gate_reasons"],
        },
    )
    if not level["promoted"]:
        label = BASELINE_LABELS.get(strongest, strongest)
        metrics["limitations"].append(
            f"Kept the baseline ({label.removeprefix('the ')}): the XGBoost challenger "
            f"did not pass the promotion gate ({' '.join(level['gate_reasons'])})"
        )
    if not level["calibrated"]:
        metrics["limitations"].append(
            "No 80% interval shown: backtest coverage was outside 70-90% or there were too few "
            "residuals to calibrate it."
        )
