from collections import defaultdict
from datetime import timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import DailyMetric, Order, OrderItem, Product, Refund, Store

ELIGIBLE_STATUSES = {"paid", "fulfilled", "completed"}


def recompute_daily_metrics(db: Session, store: Store, data_version: int) -> None:
    """Recompute store and category daily_metrics for the given data_version."""
    db.execute(
        delete(DailyMetric).where(
            DailyMetric.store_id == store.id,
            DailyMetric.data_version == data_version,
        )
    )

    tz = ZoneInfo(store.timezone)

    orders = db.execute(select(Order).where(Order.store_id == store.id)).scalars().all()
    order_by_id = {o.id: o for o in orders}

    products = db.execute(select(Product).where(Product.store_id == store.id)).scalars().all()
    product_by_id = {p.id: p for p in products}

    items = db.execute(select(OrderItem).where(OrderItem.store_id == store.id)).scalars().all()
    item_by_id = {it.id: it for it in items}

    refunds = db.execute(select(Refund).where(Refund.store_id == store.id)).scalars().all()

    # Key: (local_date, scope_type, scope_key)
    buckets: dict[tuple, dict] = defaultdict(
        lambda: {
            "gross_minor": 0,
            "discount_minor": 0,
            "refunded_minor": 0,
            "units": 0,
            "order_ids": set(),
        }
    )

    all_dates = set()

    for it in items:
        order = order_by_id.get(it.order_id)
        if order is None or order.status not in ELIGIBLE_STATUSES:
            continue
        local_date = order.ordered_at.astimezone(tz).date()
        all_dates.add(local_date)
        prod = product_by_id.get(it.product_id)
        category = prod.category if prod else "Unknown"

        gross = it.unit_price_minor * it.quantity
        for scope_type, scope_key in (("store", "all"), ("category", category), ("sku", prod.sku if prod else "UNKNOWN")):
            b = buckets[(local_date, scope_type, scope_key)]
            b["gross_minor"] += gross
            b["discount_minor"] += it.discount_minor
            b["units"] += it.quantity
            b["order_ids"].add(order.id)

    for ref in refunds:
        it = item_by_id.get(ref.item_id)
        if it is None:
            continue
        order = order_by_id.get(it.order_id)
        if order is None or order.status not in ELIGIBLE_STATUSES:
            continue
        local_date = order.ordered_at.astimezone(tz).date()
        prod = product_by_id.get(it.product_id)
        category = prod.category if prod else "Unknown"

        for scope_type, scope_key in (("store", "all"), ("category", category), ("sku", prod.sku if prod else "UNKNOWN")):
            b = buckets[(local_date, scope_type, scope_key)]
            b["refunded_minor"] += ref.amount_minor

    # Fill zero-days for store scope between min_date and max_date
    if all_dates:
        min_d, max_d = min(all_dates), max(all_dates)
        cur = min_d
        while cur <= max_d:
            _ = buckets[(cur, "store", "all")]
            cur += timedelta(days=1)

    for (d, scope_type, scope_key), vals in buckets.items():
        db.add(
            DailyMetric(
                workspace_id=store.workspace_id,
                store_id=store.id,
                date=d,
                scope_type=scope_type,
                scope_key=scope_key,
                gross_minor=vals["gross_minor"],
                discount_minor=vals["discount_minor"],
                refunded_minor=vals["refunded_minor"],
                units=vals["units"],
                order_count=len(vals["order_ids"]),
                coverage_status="complete",
                data_version=data_version,
            )
        )
