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
        }
    )

    all_dates = set()

    # Stream joined rows instead of loading every order and line as an ORM object: on a
    # 100k-line store that alone was hundreds of MB in the worker.
    eligible = list(ELIGIBLE_STATUSES)
    item_rows = db.execute(
        select(
            OrderItem.quantity,
            OrderItem.unit_price_minor,
            OrderItem.discount_minor,
            Order.id,
            Order.ordered_at,
            Product.category,
            Product.sku,
        )
        .join(Order, OrderItem.order_id == Order.id)
        .outerjoin(Product, OrderItem.product_id == Product.id)
        .where(OrderItem.store_id == store.id, Order.status.in_(eligible))
        .execution_options(yield_per=STREAM_ROWS)
    )
    for quantity, unit_price_minor, discount_minor, order_id, ordered_at, category, sku in item_rows:
        local_date = _as_utc(ordered_at).astimezone(tz).date()
        all_dates.add(local_date)
        gross = unit_price_minor * quantity
        for scope_type, scope_key in (
            ("store", "all"),
            ("category", category if category is not None else "Unknown"),
            ("sku", sku if sku is not None else "UNKNOWN"),
        ):
            b = buckets[(local_date, scope_type, scope_key)]
            b["gross_minor"] += gross
            b["discount_minor"] += discount_minor
            b["units"] += quantity
            b["order_ids"].add(order_id)

    refund_rows = db.execute(
        select(Refund.amount_minor, Order.ordered_at, Product.category, Product.sku)
        .join(OrderItem, Refund.item_id == OrderItem.id)
        .join(Order, OrderItem.order_id == Order.id)
        .outerjoin(Product, OrderItem.product_id == Product.id)
        .where(Refund.store_id == store.id, Order.status.in_(eligible))
        .execution_options(yield_per=STREAM_ROWS)
    )
    for amount_minor, ordered_at, category, sku in refund_rows:
        local_date = _as_utc(ordered_at).astimezone(tz).date()
        for scope_type, scope_key in (
            ("store", "all"),
            ("category", category if category is not None else "Unknown"),
            ("sku", sku if sku is not None else "UNKNOWN"),
        ):
            buckets[(local_date, scope_type, scope_key)]["refunded_minor"] += amount_minor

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
            "coverage_status": "complete",
            "data_version": data_version,
        }
        for (d, scope_type, scope_key), vals in buckets.items()
    ]
    for i in range(0, len(rows), STREAM_ROWS):
        db.execute(insert(DailyMetric), rows[i : i + STREAM_ROWS])
