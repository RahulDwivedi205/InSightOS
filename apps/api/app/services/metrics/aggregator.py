from collections import defaultdict
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from app.models import DailyMetric, Order, OrderItem, Product, Refund, Store
from app.models.base import new_uuid

ELIGIBLE_STATUSES = {"paid", "fulfilled", "completed"}
STREAM_ROWS = 5000


def _as_utc(ts: datetime) -> datetime:
    # Timestamps are stored in UTC. SQLite returns them without tzinfo, and astimezone() on
    # a naive value would assume the machine's own zone, shifting local dates.
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


def recompute_daily_metrics(db: Session, store: Store, data_version: int) -> None:
    """Recompute store and category daily_metrics for the given data_version."""
    db.execute(
        delete(DailyMetric).where(
            DailyMetric.store_id == store.id,
            DailyMetric.data_version == data_version,
        )
    )

    tz = ZoneInfo(store.timezone)

    # Key: (local_date, scope_type, scope_key)
    buckets: dict[tuple, dict] = defaultdict(
        lambda: {
            "gross_minor": 0,
            "discount_minor": 0,
            "refunded_minor": 0,
            "units": 0,
            "order_ids": set(),
            "cost_minor": 0,
            "costed_net_minor": 0,
            "returned_units": 0,
        }
    )

    all_dates = set()

    # No joins: on the first import every row was inserted in this same transaction, so the
    # planner has no statistics for it and once picked nested loops that rescanned order_items
    # for every refund (minutes on a 100k-line store under RLS). Products, orders and refunds
    # are small enough to hold as lookups; order lines are streamed from their own table.
    products = {
        pid: (category if category is not None else "Unknown", sku, unit_cost)
        for pid, category, sku, unit_cost in db.execute(
            select(Product.id, Product.category, Product.sku, Product.unit_cost_minor)
            .where(Product.store_id == store.id)
        )
    }
    eligible = list(ELIGIBLE_STATUSES)
    order_dates = {
        oid: _as_utc(ordered_at).astimezone(tz).date()
        for oid, ordered_at in db.execute(
            select(Order.id, Order.ordered_at).where(Order.store_id == store.id, Order.status.in_(eligible))
        )
    }
    refunds_by_item: dict = defaultdict(list)
    for item_id, amount_minor, returned in db.execute(
        select(Refund.item_id, Refund.amount_minor, Refund.returned_quantity).where(Refund.store_id == store.id)
    ):
        refunds_by_item[item_id].append((amount_minor, returned or 0))
    unknown_product = ("Unknown", None, None)

    item_rows = db.execute(
        select(
            OrderItem.id,
            OrderItem.order_id,
            OrderItem.product_id,
            OrderItem.quantity,
            OrderItem.unit_price_minor,
            OrderItem.discount_minor,
        )
        .where(OrderItem.store_id == store.id)
        .execution_options(yield_per=STREAM_ROWS)
    )
    for item_id, order_id, product_id, quantity, unit_price_minor, discount_minor in item_rows:
        local_date = order_dates.get(order_id)
        if local_date is None:  # not an eligible order
            continue
        category, sku, unit_cost = products.get(product_id, unknown_product)
        all_dates.add(local_date)
        gross = unit_price_minor * quantity
        costed = unit_cost is not None
        scopes = (("store", "all"), ("category", category), ("sku", sku if sku is not None else "UNKNOWN"))
        for scope in scopes:
            b = buckets[(local_date, *scope)]
            b["gross_minor"] += gross
            b["discount_minor"] += discount_minor
            b["units"] += quantity
            b["order_ids"].add(order_id)
            if costed:
                b["cost_minor"] += unit_cost * quantity
                b["costed_net_minor"] += gross - discount_minor
        # Refunds count against the original sale's date.
        for amount_minor, returned in refunds_by_item.get(item_id, ()):
            returned = min(returned, quantity)  # returned units go back to stock: no cost of goods
            for scope in scopes:
                b = buckets[(local_date, *scope)]
                b["refunded_minor"] += amount_minor
                b["returned_units"] += returned
                if costed:
                    b["cost_minor"] -= unit_cost * returned
                    b["costed_net_minor"] -= amount_minor

    # Fill zero-days for store scope between min_date and max_date
    if all_dates:
        min_d, max_d = min(all_dates), max(all_dates)
        cur = min_d
        while cur <= max_d:
            _ = buckets[(cur, "store", "all")]
            cur += timedelta(days=1)

    rows = [
        {
            "id": new_uuid(),
            "workspace_id": store.workspace_id,
            "store_id": store.id,
            "date": d,
            "scope_type": scope_type,
            "scope_key": scope_key,
            "gross_minor": vals["gross_minor"],
            "discount_minor": vals["discount_minor"],
            "refunded_minor": vals["refunded_minor"],
            "units": vals["units"],
            "order_count": len(vals["order_ids"]),
            "cost_minor": vals["cost_minor"],
            "costed_net_minor": vals["costed_net_minor"],
            "returned_units": vals["returned_units"],
            "coverage_status": "complete",
            "data_version": data_version,
        }
        for (d, scope_type, scope_key), vals in buckets.items()
    ]
    for i in range(0, len(rows), STREAM_ROWS):
        db.execute(insert(DailyMetric), rows[i : i + STREAM_ROWS])
