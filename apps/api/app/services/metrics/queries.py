from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import DailyMetric, Product, Refund, Store

METRIC_DEFINITIONS: dict[str, str] = {
    "gross_sales_minor": "Sum of unit_price × purchased quantity on eligible order lines (paid, fulfilled, completed), excluding shipping/tax.",
    "discount_minor": "Sum of explicit item discounts on eligible order lines.",
    "refunded_minor": "Recorded item refunds attributed to the original sale date in the store timezone.",
    "net_sales_minor": "Gross item sales minus discounts and item refunds.",
    "orders": "Distinct eligible order IDs purchased in the period, excluding canceled and pending orders.",
    "aov_minor": "Net item sales divided by eligible orders; null when orders is zero.",
    "units": "Positive purchased quantity on eligible order lines.",
}


def _compute_aov(net_sales_minor: int, orders: int) -> int | None:
    if orders <= 0:
        return None
    return int((Decimal(net_sales_minor) / Decimal(orders)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def escape_csv_cell(value: Any) -> str:
    """Escape spreadsheet formula-like cells (FR-07)."""
    text = str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{text}"
    return text


def _scope_for_category(category: str | None) -> tuple[str, str]:
    if category and category.strip() and category.strip().lower() != "all":
        return ("category", category.strip())
    return ("store", "all")


def get_data_range(db: Session, store: Store) -> dict[str, Any]:
    """First and last store-local days with an eligible order, for the current data_version.
    Screens anchor their date presets on `last`, so a store whose data stops before today
    (the demo, an old export) opens on days that have orders."""
    first, last = db.execute(
        select(func.min(DailyMetric.date), func.max(DailyMetric.date)).where(
            DailyMetric.store_id == store.id,
            DailyMetric.data_version == store.data_version,
            DailyMetric.scope_type == "store",
            DailyMetric.scope_key == "all",
            DailyMetric.order_count > 0,
        )
    ).one()
    return {
        "data_version": store.data_version,
        "timezone": store.timezone,
        "first": first.isoformat() if first else None,
        "last": last.isoformat() if last else None,
    }


def get_kpis(
    db: Session,
    store: Store,
    start: date,
    end_exclusive: date,
    category: str | None = None,
) -> dict[str, Any]:
    scope_type, scope_key = _scope_for_category(category)
    rows = (
        db.execute(
            select(DailyMetric).where(
                DailyMetric.store_id == store.id,
                DailyMetric.data_version == store.data_version,
                DailyMetric.scope_type == scope_type,
                DailyMetric.scope_key == scope_key,
                DailyMetric.date >= start,
                DailyMetric.date < end_exclusive,
            )
        )
        .scalars()
        .all()
    )

    gross = sum(r.gross_minor for r in rows)
    discounts = sum(r.discount_minor for r in rows)
    refunds = sum(r.refunded_minor for r in rows)
    net = gross - discounts - refunds
    orders = sum(r.order_count for r in rows)
    units = sum(r.units for r in rows)
    aov = _compute_aov(net, orders)

    has_refunds = db.execute(select(Refund.id).where(Refund.store_id == store.id).limit(1)).first() is not None
    coverage = "complete" if rows and all(r.coverage_status == "complete" for r in rows) else ("missing" if not rows else "partial")

    return {
        "data_version": store.data_version,
        "currency": store.currency,
        "timezone": store.timezone,
        "start": start.isoformat(),
        "end_exclusive": end_exclusive.isoformat(),
        "category": scope_key if scope_type == "category" else None,
        "metrics": {
            "gross_sales_minor": gross,
            "discount_minor": discounts,
            "refunded_minor": refunds,
            "net_sales_minor": net,
            "orders": orders,
            "aov_minor": aov,
            "units": units,
        },
        "coverage": coverage,
        "refunds_available": has_refunds,
        "definitions": METRIC_DEFINITIONS,
    }


def get_timeseries(
    db: Session,
    store: Store,
    start: date,
    end_exclusive: date,
    category: str | None = None,
) -> dict[str, Any]:
    scope_type, scope_key = _scope_for_category(category)
    rows = (
        db.execute(
            select(DailyMetric)
            .where(
                DailyMetric.store_id == store.id,
                DailyMetric.data_version == store.data_version,
                DailyMetric.scope_type == scope_type,
                DailyMetric.scope_key == scope_key,
                DailyMetric.date >= start,
                DailyMetric.date < end_exclusive,
            )
            .order_by(DailyMetric.date.asc())
        )
        .scalars()
        .all()
    )

    points_by_date: dict[date, dict[str, Any]] = {}
    for r in rows:
        net = r.gross_minor - r.discount_minor - r.refunded_minor
        points_by_date[r.date] = {
            "date": r.date.isoformat(),
            "gross_sales_minor": r.gross_minor,
            "discount_minor": r.discount_minor,
            "refunded_minor": r.refunded_minor,
            "net_sales_minor": net,
            "orders": r.order_count,
            "units": r.units,
            "aov_minor": _compute_aov(net, r.order_count),
            "coverage_status": r.coverage_status,
        }

    if scope_type != "store":
        # Category rows exist only on days with sales. A day the store has complete data
        # for but the category has no row is a real zero; days without store coverage stay
        # absent so the UI can tell zero from missing.
        covered = db.execute(
            select(DailyMetric.date).where(
                DailyMetric.store_id == store.id,
                DailyMetric.data_version == store.data_version,
                DailyMetric.scope_type == "store",
                DailyMetric.scope_key == "all",
                DailyMetric.coverage_status == "complete",
                DailyMetric.date >= start,
                DailyMetric.date < end_exclusive,
            )
        ).scalars()
        for d in covered:
            points_by_date.setdefault(
                d,
                {
                    "date": d.isoformat(),
                    "gross_sales_minor": 0,
                    "discount_minor": 0,
                    "refunded_minor": 0,
                    "net_sales_minor": 0,
                    "orders": 0,
                    "units": 0,
                    "aov_minor": None,
                    "coverage_status": "complete",
                },
            )

    points = [points_by_date[d] for d in sorted(points_by_date)]

    return {
        "data_version": store.data_version,
        "currency": store.currency,
        "timezone": store.timezone,
        "start": start.isoformat(),
        "end_exclusive": end_exclusive.isoformat(),
        "points": points,
    }


def rank_products(
    db: Session,
    store: Store,
    start: date,
    end_exclusive: date,
    category: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    products = {
        p.sku: p
        for p in db.execute(select(Product).where(Product.store_id == store.id)).scalars().all()
    }
    rows = (
        db.execute(
            select(DailyMetric).where(
                DailyMetric.store_id == store.id,
                DailyMetric.data_version == store.data_version,
                DailyMetric.scope_type == "sku",
                DailyMetric.date >= start,
                DailyMetric.date < end_exclusive,
            )
        )
        .scalars()
        .all()
    )

    agg: dict[str, dict[str, int]] = {}
    for r in rows:
        prod = products.get(r.scope_key)
        prod_cat = prod.category if prod else "Unknown"
        if category and category.strip().lower() != "all" and prod_cat != category.strip():
            continue
        bucket = agg.setdefault(
            r.scope_key,
            {"gross_sales_minor": 0, "discount_minor": 0, "refunded_minor": 0, "units": 0, "orders": 0},
        )
        bucket["gross_sales_minor"] += r.gross_minor
        bucket["discount_minor"] += r.discount_minor
        bucket["refunded_minor"] += r.refunded_minor
        bucket["units"] += r.units
        bucket["orders"] += r.order_count

    ranked = []
    for sku, vals in agg.items():
        prod = products.get(sku)
        net = vals["gross_sales_minor"] - vals["discount_minor"] - vals["refunded_minor"]
        ranked.append(
            {
                "sku": sku,
                "name": prod.name if prod else sku,
                "category": prod.category if prod else "Unknown",
                "net_sales_minor": net,
                "gross_sales_minor": vals["gross_sales_minor"],
                "units": vals["units"],
                "orders": vals["orders"],
            }
        )

    ranked.sort(key=lambda x: (-x["net_sales_minor"], -x["units"], x["sku"]))
    categories = sorted({p.category for p in products.values()})
    return {
        "data_version": store.data_version,
        "currency": store.currency,
        "start": start.isoformat(),
        "end_exclusive": end_exclusive.isoformat(),
        "categories": categories,
        "items": ranked[:limit],
    }
