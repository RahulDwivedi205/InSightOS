"""Customer segmentation, churn prediction and market basket runs: train, store, read.

Each refresh stores model runs (task customer_segmentation, churn_prediction, market_basket)
with their full evaluation report in model_runs.metrics, and one customer_scores row per
customer (segment, RFM code, churn probability, risk factors) for the segmentation run. Older
runs keep their reports (model history for the ML performance screen); only the latest run's
customer rows are kept.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.ml import basket, customers
from app.ml.inventory import inventory_status
from app.models import CustomerScore, ModelRun, Store
from app.models.base import new_uuid
from app.services.analytics.facts import StoreFacts, get_facts

logger = logging.getLogger("insightos.intelligence")
SEGMENTATION_VERSION = "seg-1.0.0"
CHURN_VERSION = "churn-1.0.0"
BASKET_VERSION = "basket-1.0.0"
CHUNK = 5000


def as_of_day(f: StoreFacts) -> int | None:
    """The day after the last eligible order: models see everything up to the data's end."""
    rng = f.day_range()
    return rng[1].toordinal() + 1 if rng else None


def _run(store: Store, task: str, algorithm: str, version: str, as_of: int, metrics: dict) -> ModelRun:
    return ModelRun(
        id=new_uuid(), workspace_id=store.workspace_id, store_id=store.id, task=task, algorithm=algorithm,
        version=version, cutoff_date=date.fromordinal(as_of - 1), data_version=store.data_version,
        metrics=metrics, status="succeeded",
    )


def refresh_customer_models(db: Session, store: Store) -> dict[str, Any]:
    f = get_facts(db, store)
    as_of = as_of_day(f)
    if as_of is None or not f.has_customers:
        return {"skipped": "no customer data"}
    out: dict[str, Any] = {}

    seg = customers.segment_customers(f, as_of)
    churn = customers.train_churn(f, as_of)
    if seg["available"]:
        seg_run = _run(store, "customer_segmentation", "rfm_rules+kmeans", SEGMENTATION_VERSION, as_of, seg["report"])
        db.add(seg_run)
        db.flush()
        old_runs = select(ModelRun.id).where(ModelRun.store_id == store.id, ModelRun.id != seg_run.id)
        db.execute(delete(CustomerScore).where(CustomerScore.store_id == store.id,
                                               CustomerScore.run_id.in_(old_runs))
                   .execution_options(synchronize_session=False))
        t = seg["table"]
        scores = churn.get("scores", {}) if churn["available"] else {}
        factors = churn.get("factors", {}) if churn["available"] else {}
        rows = []
        for k, ci in enumerate(t.index.tolist()):
            rows.append({
                "id": new_uuid(), "workspace_id": store.workspace_id, "store_id": store.id, "run_id": seg_run.id,
                "external_customer_id": f.customers[ci],
                "recency_days": int(as_of - t.last_day[k]), "frequency": int(t.frequency[k]),
                "monetary_minor": int(t.monetary[k]),
                "first_order_date": date.fromordinal(int(t.first_day[k])),
                "last_order_date": date.fromordinal(int(t.last_day[k])),
                "rfm_code": seg["rfm_codes"][k], "segment": str(seg["segments_per_customer"][k]),
                "cluster": int(seg["clusters"][k]),
                "churn_probability": round(float(scores[ci]), 4) if ci in scores else None,
                "risk_factors": factors.get(ci, []),
            })
        for i in range(0, len(rows), CHUNK):
            db.execute(CustomerScore.__table__.insert(), rows[i:i + CHUNK])
        out["segmentation_run_id"] = str(seg_run.id)
        out["customers_scored"] = len(rows)
    if churn["available"]:
        churn_run = _run(store, "churn_prediction", churn["champion"], CHURN_VERSION, as_of, churn["report"])
        db.add(churn_run)
        out["churn_champion"] = churn["champion"]
    else:
        out["churn"] = churn.get("reason")

    mined = basket.mine_pairs(f)
    if mined["available"]:
        db.add(_run(store, "market_basket", "apriori_pairs", BASKET_VERSION, as_of,
                    {**mined["report"], "rules": mined["rules"]}))
        out["basket_rules"] = len(mined["rules"])
    db.commit()
    return out


def latest_run(db: Session, store: Store, task: str, current_only: bool = True) -> ModelRun | None:
    stmt = select(ModelRun).where(ModelRun.store_id == store.id, ModelRun.task == task,
                                  ModelRun.status == "succeeded")
    if current_only:
        stmt = stmt.where(ModelRun.data_version == store.data_version)
    return db.execute(stmt.order_by(ModelRun.created_at.desc())).scalars().first()


def run_summary(run: ModelRun | None) -> dict[str, Any] | None:
    if run is None:
        return None
    return {"id": str(run.id), "task": run.task, "algorithm": run.algorithm, "version": run.version,
            "created_at": run.created_at.isoformat(), "cutoff_date": run.cutoff_date.isoformat(),
            "data_version": run.data_version}


def customer_segments(db: Session, store: Store) -> dict[str, Any]:
    seg = latest_run(db, store, "customer_segmentation")
    churn = latest_run(db, store, "churn_prediction")
    if seg is None:
        return {"available": False, "reason": "Customer models have not run for the current data yet.",
                "segmentation": None, "churn": None}
    risk = db.execute(
        select(CustomerScore.segment, func.avg(CustomerScore.churn_probability))
        .where(CustomerScore.run_id == seg.id).group_by(CustomerScore.segment)
    ).all()
    avg_risk = {s: (round(float(v), 4) if v is not None else None) for s, v in risk}
    report = dict(seg.metrics)
    for row in report.get("segments", []):
        row["avg_churn_probability"] = avg_risk.get(row["segment"])
    return {"available": True, "run": run_summary(seg), "segmentation": report,
            "churn_run": run_summary(churn), "churn": churn.metrics if churn else None}


CUSTOMER_SORTS = {
    "churn": CustomerScore.churn_probability, "monetary": CustomerScore.monetary_minor,
    "recency": CustomerScore.recency_days, "frequency": CustomerScore.frequency,
}


def customer_scores(db: Session, store: Store, segment: str | None, sort: str, limit: int, offset: int,
                    min_churn: float | None = None) -> dict[str, Any]:
    seg = latest_run(db, store, "customer_segmentation")
    if seg is None:
        return {"available": False, "total": 0, "items": []}
    stmt = select(CustomerScore).where(CustomerScore.run_id == seg.id)
    if segment:
        stmt = stmt.where(CustomerScore.segment == segment)
    if min_churn is not None:
        stmt = stmt.where(CustomerScore.churn_probability >= min_churn)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    col = CUSTOMER_SORTS.get(sort, CustomerScore.churn_probability)
    order = col.asc() if sort == "recency_asc" else col.desc().nulls_last()
    rows = db.execute(stmt.order_by(order, CustomerScore.external_customer_id).limit(limit).offset(offset)).scalars()
    return {"available": True, "total": total, "offset": offset, "limit": limit, "items": [
        {"customer": r.external_customer_id, "segment": r.segment, "rfm_code": r.rfm_code,
         "recency_days": r.recency_days, "frequency": r.frequency, "monetary_minor": r.monetary_minor,
         "first_order_date": r.first_order_date.isoformat(), "last_order_date": r.last_order_date.isoformat(),
         "churn_probability": r.churn_probability, "risk_factors": r.risk_factors, "cluster": r.cluster}
        for r in rows]}


def basket_rules(db: Session, store: Store, sku: str | None = None, limit: int = 50) -> dict[str, Any]:
    run = latest_run(db, store, "market_basket")
    if run is None:
        return {"available": False, "reason": "Basket analysis has not run for the current data yet.", "rules": []}
    rules = run.metrics.get("rules", [])
    if sku:
        rules = [r for r in rules if sku in (r["a_sku"], r["b_sku"])]
    report = {k: v for k, v in run.metrics.items() if k != "rules"}
    return {"available": True, "run": run_summary(run), "report": report, "rules": rules[:limit]}


def inventory(db: Session, store: Store) -> dict[str, Any]:
    f = get_facts(db, store)
    as_of = as_of_day(f)
    if as_of is None:
        return {"available": False, "reason": "No orders yet.", "items": []}
    return inventory_status(f, as_of)


def _forecast_summary(run: ModelRun | None) -> dict[str, Any] | None:
    if run is None:
        return None
    r = run.metrics or {}
    levels = {}
    for name, e in (r.get("levels") or {}).items():
        levels[name] = {
            "series": e["series"], "champion": e["champion"], "strongest_baseline": e["strongest_baseline"],
            "promoted": e["promoted"], "gate_reasons": e["gate_reasons"], "calibrated": e["calibrated"],
            "test_coverage": e.get("test_coverage"),
            "candidates": {n: {k: c.get(k) for k in ("wape", "mae", "rmse", "mase", "bias", "coverage", "points")}
                           for n, c in e["candidates"].items()},
        }
    return {"run": run_summary(run), "split": r.get("split"), "gate": r.get("gate"), "levels": levels,
            "features": r.get("features"), "runtime": r.get("runtime"), "portfolio": r.get("portfolio")}


def model_performance(db: Session, store: Store) -> dict[str, Any]:
    """Every model's latest evaluation for this store, exactly as stored on its run. Nothing here is
    recomputed or estimated: a model that has not run says so."""
    forecast = latest_run(db, store, "forecast_selection", current_only=False)
    anomaly_runs = db.execute(
        select(ModelRun).where(ModelRun.store_id == store.id, ModelRun.task == "anomaly_detection")
        .order_by(ModelRun.created_at.desc()).limit(10)
    ).scalars().all()
    detectors: dict[str, Any] = {}
    for run in anomaly_runs:
        detectors.setdefault(run.algorithm, {"run": run_summary(run), "metrics": run.metrics})
    seg = latest_run(db, store, "customer_segmentation", current_only=False)
    churn = latest_run(db, store, "churn_prediction", current_only=False)
    bask = latest_run(db, store, "market_basket", current_only=False)
    history = db.execute(
        select(ModelRun).where(ModelRun.store_id == store.id).order_by(ModelRun.created_at.desc()).limit(30)
    ).scalars().all()
    return {
        "data_version": store.data_version,
        "forecasting": _forecast_summary(forecast),
        "anomaly_detection": detectors or None,
        "segmentation": {"run": run_summary(seg), "report": seg.metrics} if seg else None,
        "churn": {"run": run_summary(churn), "report": churn.metrics} if churn else None,
        "market_basket": {"run": run_summary(bask), "report": {k: v for k, v in bask.metrics.items() if k != "rules"}}
        if bask else None,
        "history": [{**run_summary(r), "stale": r.data_version != store.data_version} for r in history],
        "offline_benchmarks": "ml/reports/ (forecast and anomaly benchmarks on seeded synthetic stores) and "
                              "docs/evals/ml-demo-store.md (every model against the demo store's planted labels).",
    }
