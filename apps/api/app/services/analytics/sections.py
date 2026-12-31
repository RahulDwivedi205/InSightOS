"""Payloads for the analytics screens: overview, revenue, customers, products, orders.

Each section answers one store, one period and optional category/region filters, with a
comparison period (previous equal-length period, the same dates a year earlier, or none).
Fields that need data the store has not imported (costs, regions, customer ids) are None and
listed in `limitations`, never estimated.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import CustomerScore, ModelRun, Store
from app.services.analytics import metrics as m
from app.services.analytics.facts import StoreFacts, get_facts

SECTIONS = ("overview", "revenue", "customers", "products", "orders")
REVENUE_KEYS = ("net_sales_minor", "gross_sales_minor", "discount_minor", "refunded_minor", "orders", "units",
                "aov_minor")
OVERVIEW_KEYS = (
    "net_sales_minor", "gross_sales_minor", "orders", "units", "aov_minor", "customers", "new_customers",
    "returning_customers", "repeat_purchase_rate", "refund_rate", "return_rate", "cancellation_rate",
    "discount_rate", "gross_profit_minor", "gross_margin", "units_per_order",
)


def _limitations(f: StoreFacts) -> list[str]:
    out = []
    if not f.has_costs:
        out.append("No product costs were imported (products.csv unit_cost), so profit and margins are not shown.")
    elif not np.isfinite(f.p_unit_cost).all():
        out.append("Some products have no unit cost; profit and margins cover only the products that do "
                   "(see cost_coverage).")
    if not f.has_regions:
        out.append("No order regions were imported (orders.csv region), so regional figures are not shown.")
    if not f.has_customers:
        out.append("Orders carry no customer ids, so customer metrics are not available.")
    return out


def _context(f: StoreFacts, scope: m.Scope, compare: str, section: str) -> dict[str, Any]:
    rng = f.day_range()
    prev = scope.shifted(compare)
    return {
        "section": section,
        "store_id": str(f.store_id),
        "data_version": f.data_version,
        "currency": f.currency,
        "timezone": f.timezone,
        "period": scope.describe(),
        "comparison": prev.describe() if prev else None,
        "compare": compare,
        "data_range": {"first": rng[0].isoformat(), "last": rng[1].isoformat()} if rng else None,
        "filters": {"categories": f.categories, "regions": f.regions},
        "available": {"costs": f.has_costs, "regions": f.has_regions, "customers": f.has_customers,
                      "inventory": f.has_stock},
        "limitations": _limitations(f),
    }


def overview(f: StoreFacts, scope: m.Scope, compare: str) -> dict[str, Any]:
    prev = scope.shifted(compare)
    cur = m.totals(f, scope)
    before = m.totals(f, prev) if prev else None
    return {
        **_context(f, scope, compare, "overview"),
        "metrics": cur,
        "previous": before,
        "changes": {k: m.change(cur[k], before[k]) for k in OVERVIEW_KEYS} if before else None,
        "retention_rate": m.retention(f, scope, prev),
    }


def revenue(f: StoreFacts, scope: m.Scope, compare: str, granularity: str) -> dict[str, Any]:
    prev = scope.shifted(compare)
    cur = m.totals(f, scope)
    before = m.totals(f, prev) if prev else None
    return {
        **_context(f, scope, compare, "revenue"),
        # The headline the series and the category rows add up to, with its change (the figures
        # an insight about revenue quotes, so its link lands on the same numbers).
        "metrics": {k: cur[k] for k in REVENUE_KEYS},
        "changes": {k: m.change(cur[k], before[k]) for k in REVENUE_KEYS} if before else None,
        "granularity": granularity,
        "series": m.series(f, scope, granularity),
        "previous_series": m.series(f, prev, granularity) if prev else None,
        "by_category": m.category_table(f, scope, prev),
        "discount_impact": {
            "discount_minor": cur["discount_minor"],
            "discount_rate": cur["discount_rate"],
            "discounted_order_rate": cur["discounted_order_rate"],
        },
        "refund_impact": {
            "refunded_minor": cur["refunded_minor"],
            "refund_rate": cur["refund_rate"],
            "refunded_order_rate": cur["refunded_order_rate"],
            "returned_units": cur["returned_units"],
            "return_rate": cur["return_rate"],
        },
        "profit": {
            "gross_profit_minor": cur["gross_profit_minor"],
            "gross_margin": cur["gross_margin"],
            "cost_coverage": cur["cost_coverage"],
        },
        "concentration": m.pareto(f, scope),
    }


def _latest_run(db: Session, store: Store, task: str) -> ModelRun | None:
    return db.execute(
        select(ModelRun)
        .where(ModelRun.store_id == store.id, ModelRun.task == task, ModelRun.status == "succeeded",
               ModelRun.data_version == store.data_version)
        .order_by(ModelRun.created_at.desc())
    ).scalars().first()


def customers(db: Session, store: Store, f: StoreFacts, scope: m.Scope, compare: str) -> dict[str, Any]:
    prev = scope.shifted(compare)
    cur = m.totals(f, scope)
    before = m.totals(f, prev) if prev else None
    keys = ("customers", "new_customers", "returning_customers", "repeat_purchase_rate", "aov_minor")
    run = _latest_run(db, store, "customer_segmentation")
    segments = []
    if run is not None:
        counts = db.execute(
            select(CustomerScore.segment, func.count(), func.sum(CustomerScore.monetary_minor))
            .where(CustomerScore.run_id == run.id)
            .group_by(CustomerScore.segment)
        ).all()
        total = sum(c for _, c, _ in counts) or 1
        segments = sorted(
            ({"segment": s, "customers": c, "share": round(c / total, 4), "monetary_minor": int(v or 0)}
             for s, c, v in counts),
            key=lambda r: -r["customers"],
        )
    return {
        **_context(f, scope, compare, "customers"),
        "metrics": {k: cur[k] for k in (*keys, "identified_order_share")},
        "changes": {k: m.change(cur[k], before[k]) for k in keys} if before else None,
        "retention_rate": m.retention(f, scope, prev),
        "acquisition": [{"period_start": p["period_start"], "new_customers": p["new_customers"]}
                        for p in m.series(f, scope, "month")],
        "cohorts": m.cohorts(f, scope.end_exclusive),
        "value": m.customer_value(f, scope.end_exclusive),
        "segments": segments,
        "segmentation_run": {"id": str(run.id), "created_at": run.created_at.isoformat(),
                             "algorithm": run.algorithm} if run else None,
    }


def products(
    f: StoreFacts, scope: m.Scope, compare: str, sort: str, descending: bool, limit: int, offset: int,
    search: str | None,
) -> dict[str, Any]:
    prev = scope.shifted(compare)
    table = m.product_table(f, scope, prev, sort, descending, limit, offset, search)
    declines = m.product_table(f, scope, prev, "growth", False, 10_000, 0)["items"] if prev else []
    underperforming = sorted(
        (r for r in declines
         if r["previous_net_sales_minor"] and r["previous_net_sales_minor"] > 0
         and r["growth_pct"] is not None and r["growth_pct"] <= -30),
        key=lambda r: r["net_sales_minor"] - r["previous_net_sales_minor"],
    )[:10]
    return {
        **_context(f, scope, compare, "products"),
        "table": table,
        "by_category": m.category_table(f, scope, prev),
        "concentration": m.pareto(f, scope),
        "underperforming": underperforming,
        "highest_return_rates": sorted(
            (r for r in m.product_table(f, scope, None, "return_rate", True, 10_000, 0)["items"] if r["units"] >= 20),
            key=lambda r: -(r["return_rate"] or 0),
        )[:10],
    }


def orders(f: StoreFacts, scope: m.Scope, compare: str, granularity: str) -> dict[str, Any]:
    prev = scope.shifted(compare)
    cur = m.totals(f, scope)
    before = m.totals(f, prev) if prev else None
    keys = ("orders", "orders_placed", "canceled_orders", "cancellation_rate", "units_per_order",
            "lines_per_order", "refunded_order_rate", "aov_minor")
    return {
        **_context(f, scope, compare, "orders"),
        "metrics": {k: cur[k] for k in keys},
        "changes": {k: m.change(cur[k], before[k]) for k in keys} if before else None,
        "status": m.status_distribution(f, scope),
        "regions": m.region_table(f, scope),
        "basket_sizes": m.basket_sizes(f, scope),
        "series": [{"period_start": p["period_start"], "orders": p["orders"], "aov_minor": p["aov_minor"]}
                   for p in m.series(f, scope, granularity)],
    }


def build(
    db: Session, store: Store, section: str, start: date, end: date, category: str | None,
    region: str | None, compare: str, granularity: str, sort: str = "net_sales", descending: bool = True,
    limit: int = 25, offset: int = 0, search: str | None = None,
) -> dict[str, Any]:
    f = get_facts(db, store)
    scope = m.Scope(start, end, category or None, region or None)
    if section == "overview":
        return overview(f, scope, compare)
    if section == "revenue":
        return revenue(f, scope, compare, granularity)
    if section == "customers":
        return customers(db, store, f, scope, compare)
    if section == "products":
        return products(f, scope, compare, sort, descending, limit, offset, search)
    return orders(f, scope, compare, granularity)
