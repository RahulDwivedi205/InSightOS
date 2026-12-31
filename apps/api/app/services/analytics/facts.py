"""Columnar order facts for one store and data version, held in process memory.

Postgres is the source of truth. For business analytics (customers, cohorts, regions,
products, baskets) the API loads a store's orders, lines and refunds once into numpy arrays and
answers every filter (dates, category, region) and comparison from them. A 100k-line store is a
few MB and loads in well under a second; any import, rollback or timezone change bumps the
store's data_version, which is part of the cache key, so stale facts are never used.

Every figure follows docs/metric-dictionary.md: eligible orders are paid, fulfilled or completed;
refunds count against the original sale date; local dates are in the store's timezone.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Customer, Order, OrderItem, Product, Refund, Store

ELIGIBLE = ("paid", "fulfilled", "completed")
STATUSES = ("paid", "fulfilled", "completed", "canceled", "pending")
UNKNOWN = "Unknown"
_CACHE_SIZE = 6
_cache: OrderedDict[tuple[UUID, int, str], StoreFacts] = OrderedDict()
_lock = threading.Lock()


@dataclass
class StoreFacts:
    store_id: UUID
    data_version: int
    currency: str
    timezone: str
    # products
    skus: list[str]
    product_names: list[str]
    categories: list[str]
    p_category: np.ndarray        # int index into categories
    p_unit_cost: np.ndarray       # float, nan when unknown
    p_stock: np.ndarray           # float, nan when unknown
    p_lead_time: np.ndarray       # float, nan when unknown
    # orders (every status)
    o_day: np.ndarray             # local date ordinal
    o_status: np.ndarray          # int index into STATUSES
    o_eligible: np.ndarray        # bool
    o_customer: np.ndarray        # int index into customers, -1 for guest checkout
    o_region: np.ndarray          # int index into regions, -1 when not given
    customers: list[str]
    regions: list[str]
    # order lines
    l_order: np.ndarray           # int index into orders
    l_product: np.ndarray         # int index into products
    l_qty: np.ndarray             # int
    l_gross: np.ndarray           # int minor units
    l_discount: np.ndarray        # int minor units
    l_refund: np.ndarray          # int minor units refunded on the line
    l_returned: np.ndarray        # int units returned (capped at the line's quantity)

    @property
    def has_regions(self) -> bool:
        return bool(self.regions)

    @property
    def has_customers(self) -> bool:
        return bool(self.customers)

    @property
    def has_costs(self) -> bool:
        return bool(np.isfinite(self.p_unit_cost).any())

    @property
    def has_stock(self) -> bool:
        return bool(np.isfinite(self.p_stock).any())

    def day_range(self) -> tuple[date, date] | None:
        eligible_days = self.o_day[self.o_eligible]
        if eligible_days.size == 0:
            return None
        return date.fromordinal(int(eligible_days.min())), date.fromordinal(int(eligible_days.max()))


def _local_ordinals(stamps: list[datetime], tz: ZoneInfo) -> np.ndarray:
    out = np.empty(len(stamps), dtype=np.int64)
    for i, ts in enumerate(stamps):
        aware = ts if ts.tzinfo else ts.replace(tzinfo=UTC)  # SQLite returns naive UTC
        out[i] = aware.astimezone(tz).date().toordinal()
    return out


def load_facts(db: Session, store: Store) -> StoreFacts:
    tz = ZoneInfo(store.timezone)
    products = db.execute(
        select(Product.id, Product.sku, Product.name, Product.category, Product.unit_cost_minor,
               Product.stock_on_hand, Product.lead_time_days)
        .where(Product.store_id == store.id)
        .order_by(Product.sku)
    ).all()
    product_index = {row.id: i for i, row in enumerate(products)}
    categories = sorted({row.category or UNKNOWN for row in products})
    cat_index = {c: i for i, c in enumerate(categories)}

    def num(v: int | None) -> float:
        return float("nan") if v is None else float(v)

    orders = db.execute(
        select(Order.id, Order.ordered_at, Order.status, Order.region, Customer.external_customer_id)
        .outerjoin(Customer, Customer.id == Order.customer_id)
        .where(Order.store_id == store.id)
        .order_by(Order.ordered_at, Order.id)
    ).all()
    order_index = {row.id: i for i, row in enumerate(orders)}
    customers = sorted({row.external_customer_id for row in orders if row.external_customer_id})
    cust_index = {c: i for i, c in enumerate(customers)}
    regions = sorted({row.region for row in orders if row.region})
    region_index = {r: i for i, r in enumerate(regions)}
    status_index = {s: i for i, s in enumerate(STATUSES)}

    refunds = {
        item_id: (int(amount or 0), int(returned or 0))
        for item_id, amount, returned in db.execute(
            select(Refund.item_id, func.sum(Refund.amount_minor), func.sum(Refund.returned_quantity))
            .where(Refund.store_id == store.id)
            .group_by(Refund.item_id)
        ).all()
    }
    lines = db.execute(
        select(OrderItem.id, OrderItem.order_id, OrderItem.product_id, OrderItem.quantity,
               OrderItem.unit_price_minor, OrderItem.discount_minor)
        .where(OrderItem.store_id == store.id)
    ).all()
    n = len(lines)
    l_order = np.empty(n, dtype=np.int64)
    l_product = np.empty(n, dtype=np.int64)
    l_qty = np.empty(n, dtype=np.int64)
    l_gross = np.empty(n, dtype=np.int64)
    l_discount = np.empty(n, dtype=np.int64)
    l_refund = np.zeros(n, dtype=np.int64)
    l_returned = np.zeros(n, dtype=np.int64)
    for i, (item_id, order_id, product_id, qty, price, discount) in enumerate(lines):
        l_order[i] = order_index[order_id]
        l_product[i] = product_index[product_id]
        l_qty[i] = qty
        l_gross[i] = price * qty
        l_discount[i] = discount
        refund = refunds.get(item_id)
        if refund:
            l_refund[i] = refund[0]
            l_returned[i] = min(refund[1], qty)

    o_status = np.array([status_index.get(r.status, 4) for r in orders], dtype=np.int64)
    return StoreFacts(
        store_id=store.id,
        data_version=store.data_version,
        currency=store.currency,
        timezone=store.timezone,
        skus=[r.sku for r in products],
        product_names=[r.name for r in products],
        categories=categories,
        p_category=np.array([cat_index[r.category or UNKNOWN] for r in products], dtype=np.int64),
        p_unit_cost=np.array([num(r.unit_cost_minor) for r in products], dtype=float),
        p_stock=np.array([num(r.stock_on_hand) for r in products], dtype=float),
        p_lead_time=np.array([num(r.lead_time_days) for r in products], dtype=float),
        o_day=_local_ordinals([r.ordered_at for r in orders], tz),
        o_status=o_status,
        o_eligible=o_status < 3,
        o_customer=np.array([cust_index.get(r.external_customer_id, -1) if r.external_customer_id else -1
                             for r in orders], dtype=np.int64),
        o_region=np.array([region_index[r.region] if r.region else -1 for r in orders], dtype=np.int64),
        customers=customers,
        regions=regions,
        l_order=l_order,
        l_product=l_product,
        l_qty=l_qty,
        l_gross=l_gross,
        l_discount=l_discount,
        l_refund=l_refund,
        l_returned=l_returned,
    )


def get_facts(db: Session, store: Store) -> StoreFacts:
    """The store's facts for its current data version, from memory when already loaded."""
    key = (store.id, store.data_version, store.timezone)
    with _lock:
        cached = _cache.get(key)
        if cached is not None:
            _cache.move_to_end(key)
            return cached
    facts = load_facts(db, store)
    with _lock:
        for old in [k for k in _cache if k[0] == store.id]:
            del _cache[old]  # older versions of this store are unreachable now
        _cache[key] = facts
        while len(_cache) > _CACHE_SIZE:
            _cache.popitem(last=False)
    return facts


def clear_cache() -> None:
    with _lock:
        _cache.clear()
