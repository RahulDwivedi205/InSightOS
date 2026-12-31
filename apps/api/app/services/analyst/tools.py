import uuid
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Anomaly, DailyMetric, Forecast, Import, ModelRun, Store
from app.services.metrics.queries import get_kpis, get_timeseries, rank_products

METRIC_DEF_VERSION = "1.0"


def _qid() -> str:
    return f"q_{uuid.uuid4().hex[:10]}"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def tool_get_kpis(
    db: Session,
    store: Store,
    start: date,
    end_exclusive: date,
    category: str | None = None,
) -> dict[str, Any]:
    res = get_kpis(db, store, start, end_exclusive, category=category)
    return {
        "tool": "get_kpis",
        "query_id": _qid(),
        "metric_definition_version": METRIC_DEF_VERSION,
        "calculated_at": _now_iso(),
        **res,
    }


def tool_compare_periods(
    db: Session,
    store: Store,
    current_start: date,
    current_end_exclusive: date,
    previous_start: date,
    previous_end_exclusive: date,
    category: str | None = None,
) -> dict[str, Any]:
    cur = get_kpis(db, store, current_start, current_end_exclusive, category=category)
    prev = get_kpis(db, store, previous_start, previous_end_exclusive, category=category)

    changes: dict[str, float | None] = {}
    for key in ("net_sales_minor", "gross_sales_minor", "orders", "units", "aov_minor"):
        c_val = cur["metrics"][key]
        p_val = prev["metrics"][key]
        if c_val is None or p_val is None or p_val == 0:
            changes[key] = None
        else:
            pct = (Decimal(c_val - p_val) / Decimal(p_val)) * Decimal(100)
            changes[key] = float(pct.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    return {
        "tool": "compare_periods",
        "query_id": _qid(),
        "metric_definition_version": METRIC_DEF_VERSION,
        "calculated_at": _now_iso(),
        "data_version": store.data_version,
        "currency": store.currency,
        "current": cur,
        "previous": prev,
        "change_pct": changes,
    }


def tool_explain_change(
    db: Session,
    store: Store,
    current_start: date,
    current_end_exclusive: date,
    previous_start: date,
    previous_end_exclusive: date,
) -> dict[str, Any]:
    """Deterministic decomposition of net sales change across products (contributors, not causes)."""
    # Every product must be included: truncating either side would misattribute the change.
    all_products = 10**9
    cur_prods = {
        p["sku"]: p
        for p in rank_products(db, store, current_start, current_end_exclusive, limit=all_products)["items"]
    }
    prev_prods = {
        p["sku"]: p
        for p in rank_products(db, store, previous_start, previous_end_exclusive, limit=all_products)["items"]
    }

    all_skus = set(cur_prods.keys()) | set(prev_prods.keys())
    deltas = []
    for sku in all_skus:
        c = cur_prods.get(sku)
        p = prev_prods.get(sku)
        c_net = c["net_sales_minor"] if c else 0
        p_net = p["net_sales_minor"] if p else 0
        delta = c_net - p_net
        deltas.append(
            {
                "sku": sku,
                "name": (c or p)["name"],
                "current_net_minor": c_net,
                "previous_net_minor": p_net,
                "delta_minor": delta,
            }
        )

    deltas.sort(key=lambda x: abs(x["delta_minor"]), reverse=True)
    return {
        "tool": "explain_change",
        "query_id": _qid(),
        "metric_definition_version": METRIC_DEF_VERSION,
        "calculated_at": _now_iso(),
        "data_version": store.data_version,
        "currency": store.currency,
        "current_start": current_start.isoformat(),
        "current_end_exclusive": current_end_exclusive.isoformat(),
        "previous_start": previous_start.isoformat(),
        "previous_end_exclusive": previous_end_exclusive.isoformat(),
        "top_contributors": deltas[:5],
    }


def tool_get_timeseries(
    db: Session,
    store: Store,
    start: date,
    end_exclusive: date,
    category: str | None = None,
) -> dict[str, Any]:
    res = get_timeseries(db, store, start, end_exclusive, category=category)
    return {
        "tool": "get_timeseries",
        "query_id": _qid(),
        "metric_definition_version": METRIC_DEF_VERSION,
        "calculated_at": _now_iso(),
        **res,
    }


def tool_rank_products(
    db: Session,
    store: Store,
    start: date,
    end_exclusive: date,
    category: str | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    res = rank_products(db, store, start, end_exclusive, category=category, limit=limit)
    return {
        "tool": "rank_products",
        "query_id": _qid(),
        "metric_definition_version": METRIC_DEF_VERSION,
        "calculated_at": _now_iso(),
        **res,
    }


def tool_get_forecast(
    db: Session,
    store: Store,
    scope_type: str = "store",
    scope_key: str = "all",
) -> dict[str, Any]:
    # Latest run that actually produced points for this scope; a newer run for a different
    # scope must not hide it.
    scoped_run_ids = select(Forecast.run_id).where(
        Forecast.store_id == store.id,
        Forecast.scope_type == scope_type,
        Forecast.scope_key == scope_key,
    )
    run = db.execute(
        select(ModelRun)
        .where(
            ModelRun.store_id == store.id,
            ModelRun.task == "demand_forecast",
            ModelRun.status == "succeeded",
            ModelRun.id.in_(scoped_run_ids),
        )
        .order_by(ModelRun.created_at.desc())
    ).scalars().first()

    if run is None:
        return {
            "tool": "get_forecast",
            "query_id": _qid(),
            "calculated_at": _now_iso(),
            "data_version": store.data_version,
            "available": False,
            "points": [],
            "limitations": ["No forecast run has been generated for this store yet."],
        }

    points = (
        db.execute(
            select(Forecast)
            .where(
                Forecast.run_id == run.id,
                Forecast.scope_type == scope_type,
                Forecast.scope_key == scope_key,
            )
            .order_by(Forecast.forecast_date.asc())
        )
        .scalars()
        .all()
    )
    return {
        "tool": "get_forecast",
        "query_id": _qid(),
        "calculated_at": _now_iso(),
        "data_version": run.data_version,
        "available": len(points) > 0,
        "algorithm": run.algorithm,
        "cutoff_date": run.cutoff_date.isoformat(),
        "metrics": run.metrics,
        "points": [
            {
                "date": p.forecast_date.isoformat(),
                "point_units": p.point_units,
                "lower_units": p.lower_units,
                "upper_units": p.upper_units,
            }
            for p in points
        ],
    }


def tool_list_alerts(db: Session, store: Store, limit: int = 10) -> dict[str, Any]:
    rows = (
        db.execute(
            select(Anomaly)
            .where(Anomaly.store_id == store.id)
            .order_by(Anomaly.event_date.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return {
        "tool": "list_alerts",
        "query_id": _qid(),
        "calculated_at": _now_iso(),
        "data_version": store.data_version,
        "items": [
            {
                "event_date": a.event_date.isoformat(),
                "metric": a.metric,
                "observed": a.observed,
                "expected": a.expected,
                "severity": a.severity,
                "status": a.status,
            }
            for a in rows
        ],
    }


def tool_get_data_status(db: Session, store: Store) -> dict[str, Any]:
    min_d, max_d = db.execute(
        select(func.min(DailyMetric.date), func.max(DailyMetric.date)).where(
            DailyMetric.store_id == store.id,
            DailyMetric.data_version == store.data_version,
            DailyMetric.scope_type == "store",
            DailyMetric.scope_key == "all",
        )
    ).one()
    latest_imp = db.execute(
        select(Import).where(Import.store_id == store.id).order_by(Import.created_at.desc())
    ).scalars().first()

    return {
        "tool": "get_data_status",
        "query_id": _qid(),
        "calculated_at": _now_iso(),
        "data_version": store.data_version,
        "currency": store.currency,
        "timezone": store.timezone,
        "min_date": min_d.isoformat() if min_d else None,
        "max_date": max_d.isoformat() if max_d else None,
        "latest_import_status": latest_imp.status if latest_imp else None,
    }


# --- Business analytics, customer and inventory tools (read-only, same facts as the screens) ---

def _facts(db: Session, store: Store):
    from app.services.analytics.facts import get_facts

    return get_facts(db, store)


def tool_get_business_metrics(
    db: Session, store: Store, start: date, end_exclusive: date, category: str | None = None,
    region: str | None = None,
) -> dict[str, Any]:
    """Totals the Analytics overview shows: sales, customers, rates and, when costs were imported, profit."""
    from app.services.analytics import metrics as m

    f = _facts(db, store)
    scope = m.Scope(start, end_exclusive, category, region)
    return {
        "tool": "get_business_metrics",
        "query_id": _qid(),
        "calculated_at": _now_iso(),
        "data_version": store.data_version,
        "start": start.isoformat(),
        "end_exclusive": end_exclusive.isoformat(),
        "category": category,
        "region": region,
        "available": {"costs": f.has_costs, "regions": f.has_regions, "customers": f.has_customers},
        "metrics": m.totals(f, scope),
    }


def tool_category_breakdown(db: Session, store: Store, start: date, end_exclusive: date) -> dict[str, Any]:
    from app.services.analytics import metrics as m

    f = _facts(db, store)
    scope = m.Scope(start, end_exclusive)
    return {
        "tool": "category_breakdown",
        "query_id": _qid(),
        "calculated_at": _now_iso(),
        "data_version": store.data_version,
        "start": start.isoformat(),
        "end_exclusive": end_exclusive.isoformat(),
        "items": m.category_table(f, scope, scope.shifted("previous")),
    }


def tool_customer_segments(db: Session, store: Store) -> dict[str, Any]:
    from app.services.intelligence import customer_segments

    return {"tool": "customer_segments", "query_id": _qid(), "calculated_at": _now_iso(),
            "data_version": store.data_version, **customer_segments(db, store)}


def tool_inventory_status(db: Session, store: Store) -> dict[str, Any]:
    from app.services.intelligence import inventory

    return {"tool": "inventory_status", "query_id": _qid(), "calculated_at": _now_iso(),
            "data_version": store.data_version, **inventory(db, store)}


def tool_basket_rules(db: Session, store: Store, limit: int = 5) -> dict[str, Any]:
    from app.services.intelligence import basket_rules

    return {"tool": "basket_rules", "query_id": _qid(), "calculated_at": _now_iso(),
            "data_version": store.data_version, **basket_rules(db, store, limit=limit)}


def tool_get_insights(db: Session, store: Store) -> dict[str, Any]:
    from app.services.insights import build_insights

    return {"tool": "get_insights", "query_id": _qid(), "calculated_at": _now_iso(),
            "data_version": store.data_version, **build_insights(db, store)}
