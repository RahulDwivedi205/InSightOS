"""Anomaly detection for a store (FR-05, PRD 7.2): store and category scopes, net sales and units.

Scoring lives in app.ml.anomaly (shared with the offline benchmark). This module loads the store's
complete daily aggregates, records each scan as an `anomaly_detection` model run, suppresses
duplicates per (metric, scope, day), and labels alerts on days older than the latest week as
historical backfill, so the first scan of a year of data does not raise dozens of "new" alerts.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ml import config
from app.ml.anomaly import build_scopes, detect_scope, severity
from app.models import Anomaly, DailyMetric, ModelRun, Product, Store

MIN_DAYS = 14
NOTE = "Statistical deviation from this scope's own recent same-weekday history; not a causal diagnosis."


def _net(row) -> float:
    return float(row.gross_minor - row.discount_minor - row.refunded_minor)


def detect_store_anomalies(db: Session, store: Store) -> list[Anomaly]:
    rows = (
        db.execute(
            select(DailyMetric).where(
                DailyMetric.store_id == store.id,
                DailyMetric.data_version == store.data_version,
                DailyMetric.coverage_status == "complete",
                DailyMetric.scope_type.in_(("store", "category", "sku")),
            )
        )
        .scalars()
        .all()
    )
    store_rows = sorted((r for r in rows if r.scope_type == "store"), key=lambda r: r.date)
    if len(store_rows) < MIN_DAYS:
        return []
    dates = [r.date for r in store_rows]
    index = {d: i for i, d in enumerate(dates)}
    n = len(dates)

    def arrays(source) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        sales, units, orders = np.zeros(n), np.zeros(n), np.zeros(n)
        for r in source:
            i = index.get(r.date)
            if i is not None:  # only the store's complete days; a missing category day stays 0
                sales[i], units[i], orders[i] = _net(r), r.units, r.order_count
        return sales, units, orders

    by_category: dict[str, list[DailyMetric]] = defaultdict(list)
    by_sku_day: dict[date, list[DailyMetric]] = defaultdict(list)
    for r in rows:
        if r.scope_type == "category":
            by_category[r.scope_key].append(r)
        elif r.scope_type == "sku":
            by_sku_day[r.date].append(r)
    first_sale = {
        k: index[min(r.date for r in v)] for k, v in by_category.items() if any(r.date in index for r in v)
    }
    categories = {k: arrays(v) for k, v in by_category.items() if k in first_sale}
    sku_category = dict(
        db.execute(select(Product.sku, Product.category).where(Product.store_id == store.id)).all()
    )

    existing = {
        (a.metric, a.scope_type, a.scope_key, a.event_date)
        for a in db.execute(select(Anomaly).where(Anomaly.store_id == store.id)).scalars()
    }
    latest = dates[-1]
    run = ModelRun(
        workspace_id=store.workspace_id,
        store_id=store.id,
        task="anomaly_detection",
        algorithm=config.DETECTOR,
        version=config.ANOMALY_VERSION,
        cutoff_date=latest,
        data_version=store.data_version,
        metrics={},
        status="succeeded",
    )
    db.add(run)
    db.flush()

    created: list[Anomaly] = []
    scopes = build_scopes(dates, arrays(store_rows), categories)
    for scope in scopes:
        # A category's first weeks have no history of their own: don't judge its launch.
        start = first_sale.get(scope.scope_key, 0) + 28 if scope.scope_type == "category" else 0
        for metric, i, s, rule in detect_scope(scope):
            if i < start:
                continue
            day = dates[i]
            key = (metric, scope.scope_type, scope.scope_key, day)
            if key in existing:
                continue
            observed = (scope.net_sales if metric == "net_sales_minor" else scope.units)[i]
            expected = float(s.expected[i])
            z = float(s.z[i])
            contributors = [
                r for r in by_sku_day.get(day, [])
                if scope.scope_type == "store" or sku_category.get(r.scope_key) == scope.scope_key
            ]
            top = sorted(contributors, key=lambda r: -_net(r))[:3]
            quality = ["few_samples"] if s.samples[i] < config.SEVERITY_MIN_SAMPLES else []
            anomaly = Anomaly(
                workspace_id=store.workspace_id,
                store_id=store.id,
                run_id=run.id,
                event_date=day,
                scope_type=scope.scope_type,
                scope_key=scope.scope_key,
                metric=metric,
                observed=round(float(observed), 2),
                expected=round(expected, 2),
                score=round(abs(z), 2),
                severity=severity(float(observed), expected, int(s.samples[i])),
                status="open",
                is_backfill=(latest - day).days > config.BACKFILL_AFTER_DAYS,
                evidence={
                    "rule": rule,
                    "detector": config.DETECTOR,
                    "model_version": config.ANOMALY_VERSION,
                    "direction": "spike" if observed > expected else "drop",
                    "deviation_pct": round((observed - expected) / expected * 100, 2) if expected else None,
                    "robust_z": round(z, 2),
                    "lookback_samples": int(s.samples[i]),
                    "mad": round(float(s.mad[i]), 2),
                    "expected_orders": round(float(s.expected_orders[i]), 1),
                    "data_quality": quality,
                    "top_contributors": [
                        {"sku": r.scope_key, "units": r.units, "net_sales_minor": int(_net(r))} for r in top
                    ],
                    "note": NOTE,
                },
            )
            db.add(anomaly)
            existing.add(key)
            created.append(anomaly)

    run.metrics = {
        "detector": config.DETECTOR,
        "scopes": len(scopes),
        "days": n,
        "new_alerts": sum(1 for a in created if not a.is_backfill),
        "backfill_alerts": sum(1 for a in created if a.is_backfill),
        "config": {
            "lookback_days": config.ANOMALY_LOOKBACK_DAYS,
            "robust_z_alert": config.ROBUST_Z_ALERT,
            "log_scale": config.ANOMALY_LOG_SCALE,
            "level_adjust": config.ANOMALY_LEVEL_ADJUST,
            "low_volume_orders": config.LOW_VOLUME_ORDERS,
            "materiality": config.MATERIALITY,
        },
    }
    db.commit()
    for a in created:
        db.refresh(a)
    return created


def detect_rate_anomalies(db: Session, store: Store) -> list[Anomaly]:
    """Cancellation rate, refund rate and order volume alerts (app.ml.rate_monitor), recorded as
    their own `anomaly_detection` run so the net sales / units detector's runs stay comparable."""
    from app.ml import rate_monitor
    from app.services.analytics.facts import get_facts

    f = get_facts(db, store)
    if len(f.o_day) == 0:
        return []
    latest = date.fromordinal(int(f.o_day.max()))
    alerts = rate_monitor.detect(f)
    existing = {
        (a.metric, a.scope_type, a.scope_key, a.event_date)
        for a in db.execute(select(Anomaly).where(Anomaly.store_id == store.id)).scalars()
    }
    run = ModelRun(
        workspace_id=store.workspace_id, store_id=store.id, task="anomaly_detection",
        algorithm="rate_monitor", version=rate_monitor.VERSION, cutoff_date=latest,
        data_version=store.data_version, metrics={}, status="succeeded",
    )
    db.add(run)
    db.flush()
    created: list[Anomaly] = []
    for a in alerts:
        key = (a.metric, a.scope_type, a.scope_key, a.event_date)
        if key in existing:
            continue
        # A refund window can only be judged once its sales are old enough for refunds to arrive.
        delay = rate_monitor.REFUND_MATURITY_DAYS + rate_monitor.REFUND_WINDOW if a.metric == "refund_rate" else 0
        anomaly = Anomaly(
            workspace_id=store.workspace_id, store_id=store.id, run_id=run.id, event_date=a.event_date,
            scope_type=a.scope_type, scope_key=a.scope_key, metric=a.metric,
            observed=round(a.observed, 4), expected=round(a.expected, 4), score=round(abs(a.z), 2),
            severity=rate_monitor.severity(a), status="open",
            is_backfill=(latest - a.event_date).days > config.BACKFILL_AFTER_DAYS + delay,
            evidence=a.evidence,
        )
        db.add(anomaly)
        existing.add(key)
        created.append(anomaly)
    run.metrics = {
        "detector": "rate_monitor", "version": rate_monitor.VERSION,
        "new_alerts": sum(1 for a in created if not a.is_backfill),
        "backfill_alerts": sum(1 for a in created if a.is_backfill),
        "metrics": ["cancellation_rate", "refund_rate", "order_count"],
    }
    db.commit()
    return created
