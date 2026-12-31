import logging
import time
from collections.abc import Iterator
from typing import Any

from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session

from app.models import Customer, Import, ImportLineage, Order, OrderItem, Product, Refund, Store
from app.models.base import new_uuid
from app.services.ingestion.validator import StagedImportData
from app.services.metrics.aggregator import recompute_daily_metrics

logger = logging.getLogger("insightos.ingestion")


def item_entity_key(external_order_id: str, external_line_id: str) -> str:
    """Lineage key for an order line; order IDs are unique per store, line IDs per order."""
    return f"{external_order_id}|{external_line_id}"


PRODUCT_EXTRAS = ("unit_cost_minor", "stock_on_hand", "lead_time_days")


def order_lineage_value(row: dict[str, Any]) -> dict[str, Any]:
    value = {
        "external_order_id": row["external_order_id"],
        "ordered_at": row["ordered_at"].isoformat(),
        "status": row["status"],
        "currency": row["currency"],
        "external_customer_id": row["external_customer_id"],
    }
    if "region" in row:
        value["region"] = row["region"]
    return value


def refund_lineage_value(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "external_refund_id": row["external_refund_id"],
        "external_line_id": row["external_line_id"],
        "external_order_id": row["external_order_id"],
        "refunded_at": row["refunded_at"].isoformat(),
        "amount_minor": row["amount_minor"],
        "returned_quantity": row["returned_quantity"],
    }


# Rows per INSERT/UPDATE batch. Committing builds plain dicts and writes them in batches
# rather than holding one ORM object per row: a 100k-line import peaked near 800 MB as
# ORM objects, which a 512 MB worker cannot survive.
CHUNK = 5000


def _chunks(rows: list[Any]) -> Iterator[list[Any]]:
    for i in range(0, len(rows), CHUNK):
        yield rows[i : i + CHUNK]


def bulk_insert(db: Session, model: type, rows: list[dict[str, Any]]) -> None:
    for chunk in _chunks(rows):
        db.execute(insert(model), chunk)


def bulk_update(db: Session, model: type, rows: list[dict[str, Any]]) -> None:
    # ORM bulk UPDATE by primary key: every dict carries "id". Rows are grouped by the columns
    # they set (an optional column such as region is present only for some files).
    groups: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault(tuple(sorted(row)), []).append(row)
    for group in groups.values():
        for chunk in _chunks(group):
            db.execute(update(model), chunk)


class _Phases:
    """Seconds spent in each step of a commit, logged once at the end (operators can see
    where a slow import spends its time, e.g. against a host's time limit)."""

    def __init__(self) -> None:
        self.start = self.mark = time.perf_counter()
        self.seconds: dict[str, float] = {}

    def done(self, name: str) -> None:
        now = time.perf_counter()
        self.seconds[name] = round(now - self.mark, 2)
        self.mark = now

    def log(self, imp: Import, rows: int) -> None:
        parts = " ".join(f"{k}={v}" for k, v in self.seconds.items())
        total = round(time.perf_counter() - self.start, 2)
        logger.info("commit_phases import_id=%s rows=%s %s total=%s", imp.id, rows, parts, total)


class _LineageWriter:
    """Every entity this import writes is recorded so FR-08 deletion can restore the last
    surviving version from another active import, or remove it entirely. Written in
    batches as the commit goes; sequence numbers keep the order entities were applied."""

    def __init__(self, db: Session, store: Store, imp: Import) -> None:
        self.db = db
        self.base = {"workspace_id": store.workspace_id, "store_id": store.id, "import_id": imp.id}
        self.seq = 0
        self.buffer: list[dict[str, Any]] = []

    def add(
        self,
        entity_type: str,
        entity_key: str,
        next_value: dict[str, Any],
        previous_value: dict[str, Any] | None = None,
    ) -> None:
        self.seq += 1
        self.buffer.append(
            {
                "id": new_uuid(),
                **self.base,
                "entity_type": entity_type,
                "entity_key": entity_key,
                "sequence": self.seq,
                "previous_value": previous_value,
                "next_value": next_value,
            }
        )
        if len(self.buffer) >= CHUNK:
            self.flush()

    def flush(self) -> None:
        if self.buffer:
            self.db.execute(insert(ImportLineage), self.buffer)
            self.buffer = []


def commit_staged_import(
    db: Session,
    imp: Import,
    store: Store,
    staged: StagedImportData,
) -> Import:
    """Transactionally and idempotently commit validated staged records."""
    if imp.status == "succeeded":
        return imp

    new_version = store.data_version + 1
    tenant = {"workspace_id": store.workspace_id, "store_id": store.id}
    lineage = _LineageWriter(db, store, imp)
    phases = _Phases()

    # 1. Upsert Products (a handful of rows: ORM objects are fine here)
    existing_products = {
        p.sku: p
        for p in db.execute(select(Product).where(Product.store_id == store.id)).scalars().all()
    }
    for prod_row in staged.products:
        sku = prod_row["sku"]
        existing = existing_products.get(sku)
        extras = {k: prod_row[k] for k in PRODUCT_EXTRAS if k in prod_row}  # columns the file had
        if existing is None:
            p = Product(
                **tenant, sku=sku, name=prod_row["name"], category=prod_row["category"], active=True,
                **extras,
            )
            db.add(p)
            existing_products[sku] = p
            lineage.add("product", sku, prod_row)
        else:
            prev = {"sku": existing.sku, "name": existing.name, "category": existing.category,
                    **{k: getattr(existing, k) for k in PRODUCT_EXTRAS}}
            existing.name = prod_row["name"]
            existing.category = prod_row["category"]
            for key, value in extras.items():
                setattr(existing, key, value)
            lineage.add("product", sku, prod_row, previous_value=prev)

    # Ensure products exist for any SKUs referenced only in order_items
    for item_row in staged.order_items:
        sku = item_row["sku"]
        if sku not in existing_products:
            p = Product(**tenant, sku=sku, name=sku, category="Unknown", active=True)
            db.add(p)
            existing_products[sku] = p
            lineage.add(
                "product",
                sku,
                {"sku": sku, "name": sku, "category": "Unknown", "auto_created": True},
            )
    db.flush()  # product ids, before order lines reference them
    product_ids = {sku: p.id for sku, p in existing_products.items()}

    phases.done("products")

    # 2. Upsert Customers & Orders
    customer_ids: dict[str, Any] = dict(
        db.execute(
            select(Customer.external_customer_id, Customer.id).where(Customer.store_id == store.id)
        ).all()
    )
    order_ids: dict[str, Any] = dict(
        db.execute(
            select(Order.external_order_id, Order.id).where(Order.store_id == store.id)
        ).all()
    )
    new_customers: list[dict[str, Any]] = []
    new_orders: dict[str, dict[str, Any]] = {}
    changed_orders: dict[Any, dict[str, Any]] = {}

    for order_row in staged.orders:
        ext_cust_id = order_row["external_customer_id"]
        cust_uuid = None
        if ext_cust_id:
            cust_uuid = customer_ids.get(ext_cust_id)
            if cust_uuid is None:
                cust_uuid = new_uuid()
                customer_ids[ext_cust_id] = cust_uuid
                new_customers.append(
                    {"id": cust_uuid, **tenant, "external_customer_id": ext_cust_id}
                )

        ext_order_id = order_row["external_order_id"]
        fields = {
            "customer_id": cust_uuid,
            "ordered_at": order_row["ordered_at"],
            "status": order_row["status"],
            "currency": order_row["currency"],
        }
        if "region" in order_row:
            fields["region"] = order_row["region"]
        if ext_order_id in new_orders:  # repeated in this file: the last row wins
            new_orders[ext_order_id].update(fields)
        elif ext_order_id in order_ids:
            changed_orders[order_ids[ext_order_id]] = {"id": order_ids[ext_order_id], **fields}
        else:
            order_ids[ext_order_id] = new_uuid()
            new_orders[ext_order_id] = {
                "id": order_ids[ext_order_id],
                **tenant,
                "external_order_id": ext_order_id,
                **fields,
            }
        lineage.add("order", ext_order_id, order_lineage_value(order_row))

    bulk_insert(db, Customer, new_customers)
    bulk_insert(db, Order, list(new_orders.values()))
    bulk_update(db, Order, list(changed_orders.values()))
    del new_customers, new_orders, changed_orders, customer_ids

    phases.done("orders")

    # 3. Upsert Order Items
    item_ids: dict[tuple[Any, str], Any] = {
        (order_id, line_id): item_id
        for order_id, line_id, item_id in db.execute(
            select(OrderItem.order_id, OrderItem.external_line_id, OrderItem.id).where(
                OrderItem.store_id == store.id
            )
        ).all()
    }
    new_items: dict[tuple[Any, str], dict[str, Any]] = {}
    changed_items: dict[Any, dict[str, Any]] = {}

    for item_row in staged.order_items:
        order_id = order_ids.get(item_row["external_order_id"])
        product_id = product_ids.get(item_row["sku"])
        if order_id is None or product_id is None:
            continue
        key = (order_id, item_row["external_line_id"])
        fields = {
            "product_id": product_id,
            "quantity": item_row["quantity"],
            "unit_price_minor": item_row["unit_price_minor"],
            "discount_minor": item_row["discount_minor"],
        }
        if key in new_items:
            new_items[key].update(fields)
        elif key in item_ids:
            changed_items[item_ids[key]] = {"id": item_ids[key], **fields}
        else:
            item_ids[key] = new_uuid()
            new_items[key] = {
                "id": item_ids[key],
                **tenant,
                "order_id": order_id,
                "external_line_id": item_row["external_line_id"],
                **fields,
            }
        lineage.add(
            "order_item",
            item_entity_key(item_row["external_order_id"], item_row["external_line_id"]),
            dict(item_row),
        )

    bulk_insert(db, OrderItem, list(new_items.values()))
    bulk_update(db, OrderItem, list(changed_items.values()))
    del new_items, changed_items

    phases.done("items")

    # 4. Upsert Refunds
    refund_ids: dict[str, Any] = dict(
        db.execute(
            select(Refund.external_refund_id, Refund.id).where(Refund.store_id == store.id)
        ).all()
    )
    new_refunds: dict[str, dict[str, Any]] = {}
    changed_refunds: dict[Any, dict[str, Any]] = {}

    for ref_row in staged.refunds:
        order_id = order_ids.get(ref_row["external_order_id"])
        if order_id is None:
            continue
        item_id = item_ids.get((order_id, ref_row["external_line_id"]))
        if item_id is None:
            continue
        ext_ref_id = ref_row["external_refund_id"]
        fields = {
            "refunded_at": ref_row["refunded_at"],
            "amount_minor": ref_row["amount_minor"],
            "returned_quantity": ref_row["returned_quantity"],
        }
        if ext_ref_id in new_refunds:
            new_refunds[ext_ref_id].update(fields)
        elif ext_ref_id in refund_ids:
            changed_refunds[refund_ids[ext_ref_id]] = {"id": refund_ids[ext_ref_id], **fields}
        else:
            refund_ids[ext_ref_id] = new_uuid()
            new_refunds[ext_ref_id] = {
                "id": refund_ids[ext_ref_id],
                **tenant,
                "item_id": item_id,
                "external_refund_id": ext_ref_id,
                **fields,
            }
        lineage.add("refund", ext_ref_id, refund_lineage_value(ref_row))

    bulk_insert(db, Refund, list(new_refunds.values()))
    bulk_update(db, Refund, list(changed_refunds.values()))
    lineage.flush()
    del new_refunds, changed_refunds, order_ids, item_ids, refund_ids

    phases.done("refunds")

    # 5. Update Store data_version & recompute daily_metrics
    db.flush()
    store.data_version = new_version
    recompute_daily_metrics(db, store, new_version)
    phases.done("metrics")

    imp.status = "succeeded"
    imp.data_version = new_version
    imp.counts = {
        **(imp.counts or {}),
        "committed_orders": len(staged.orders),
        "committed_order_items": len(staged.order_items),
        "committed_products": len(staged.products),
        "committed_refunds": len(staged.refunds),
    }
    db.commit()
    phases.done("db_commit")
    phases.log(imp, len(staged.orders) + len(staged.order_items) + len(staged.refunds))
    db.refresh(imp)
    return imp
