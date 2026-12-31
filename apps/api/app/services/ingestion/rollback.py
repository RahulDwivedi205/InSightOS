"""FR-08: remove one import's data by restoring each entity it wrote to its last surviving
version from another active import, or deleting it when no other import supplied it.

Lineage rows (written by the committer) are the source of truth, so rollback does not
depend on raw upload files, which expire under the retention policy.
"""

from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Customer, Import, ImportLineage, Order, OrderItem, Product, Refund, Store
from app.models.base import new_uuid
from app.services.ingestion.committer import bulk_insert, bulk_update, item_entity_key

_IN_CHUNK = 5000


def _chunks(values: Iterable[Any]) -> Iterable[list[Any]]:
    buf: list[Any] = []
    for v in values:
        buf.append(v)
        if len(buf) >= _IN_CHUNK:
            yield buf
            buf = []
    if buf:
        yield buf


def _surviving_versions(
    db: Session, store: Store, imp: Import, entity_type: str, keys: set[str]
) -> dict[str, dict[str, Any]]:
    """Latest next_value per key among the store's other succeeded imports, in commit order."""
    surviving: dict[str, dict[str, Any]] = {}
    for chunk in _chunks(sorted(keys)):
        rows = db.execute(
            select(ImportLineage.entity_key, ImportLineage.next_value)
            .join(Import, Import.id == ImportLineage.import_id)
            .where(
                ImportLineage.store_id == store.id,
                ImportLineage.entity_type == entity_type,
                ImportLineage.import_id != imp.id,
                ImportLineage.entity_key.in_(chunk),
                Import.status == "succeeded",
            )
            .order_by(Import.data_version.asc(), ImportLineage.sequence.asc())
        ).all()
        for key, value in rows:
            if value is not None:
                surviving[key] = value
    return surviving


def rollback_import(db: Session, imp: Import, store: Store) -> dict[str, int]:
    """Undo an import's writes. Caller commits, bumps data_version and recomputes aggregates.

    Set-based: entity ids come from (external key, id) tuples and deletes/updates run in
    batches, so removing a 100k-line import is a handful of statements rather than one or
    more per row inside the request."""
    keys_by_type: dict[str, set[str]] = defaultdict(set)
    for entity_type, entity_key in db.execute(
        select(ImportLineage.entity_type, ImportLineage.entity_key).where(
            ImportLineage.import_id == imp.id
        )
    ).all():
        keys_by_type[entity_type].add(entity_key)

    surviving = {
        etype: _surviving_versions(db, store, imp, etype, keys)
        for etype, keys in keys_by_type.items()
    }

    def gone(entity_type: str) -> list[str]:
        return sorted(keys_by_type.get(entity_type, set()) - surviving.get(entity_type, {}).keys())

    order_ids: dict[str, Any] = dict(
        db.execute(select(Order.external_order_id, Order.id).where(Order.store_id == store.id)).all()
    )
    item_ids: dict[str, Any] = {
        item_entity_key(ext_order, ext_line): item_id
        for ext_order, ext_line, item_id in db.execute(
            select(Order.external_order_id, OrderItem.external_line_id, OrderItem.id)
            .join(Order, OrderItem.order_id == Order.id)
            .where(OrderItem.store_id == store.id)
        ).all()
    }
    products_by_sku = {
        p.sku: p
        for p in db.execute(select(Product).where(Product.store_id == store.id)).scalars().all()
    }
    counts = {"deleted": 0, "restored": 0}
    no_sync = {"synchronize_session": False}

    # Pass 1: delete entities with no surviving version, children before parents.
    for chunk in _chunks(gone("refund")):
        res = db.execute(
            delete(Refund)
            .where(Refund.store_id == store.id, Refund.external_refund_id.in_(chunk))
            .execution_options(**no_sync)
        )
        counts["deleted"] += res.rowcount or 0

    gone_items = [item_ids.pop(key) for key in gone("order_item") if key in item_ids]
    for chunk in _chunks(gone_items):
        # Refunds attached to these lines from other imports cannot stand without them.
        db.execute(
            delete(Refund)
            .where(Refund.store_id == store.id, Refund.item_id.in_(chunk))
            .execution_options(**no_sync)
        )
        db.execute(
            delete(OrderItem)
            .where(OrderItem.store_id == store.id, OrderItem.id.in_(chunk))
            .execution_options(**no_sync)
        )
    counts["deleted"] += len(gone_items)

    gone_order_keys = [key for key in gone("order") if key in order_ids]
    gone_orders = [order_ids.pop(key) for key in gone_order_keys]
    for chunk in _chunks(gone_orders):
        lines = select(OrderItem.id).where(OrderItem.store_id == store.id, OrderItem.order_id.in_(chunk))
        db.execute(
            delete(Refund)
            .where(Refund.store_id == store.id, Refund.item_id.in_(lines))
            .execution_options(**no_sync)
        )
        db.execute(
            delete(OrderItem)
            .where(OrderItem.store_id == store.id, OrderItem.order_id.in_(chunk))
            .execution_options(**no_sync)
        )
        db.execute(
            delete(Order).where(Order.store_id == store.id, Order.id.in_(chunk)).execution_options(**no_sync)
        )
    counts["deleted"] += len(gone_orders)
    if gone_order_keys:
        # Their lines went with them.
        removed = set(gone_order_keys)
        item_ids = {k: v for k, v in item_ids.items() if k.split("|", 1)[0] not in removed}

    for sku in gone("product"):
        prod = products_by_sku.get(sku)
        if prod is None:
            continue
        still_referenced = db.execute(
            select(OrderItem.id).where(OrderItem.product_id == prod.id).limit(1)
        ).first()
        if still_referenced is None:
            products_by_sku.pop(sku)
            db.delete(prod)
            counts["deleted"] += 1
    db.flush()

    # Pass 2: restore surviving versions, parents before children.
    for sku, value in surviving.get("product", {}).items():
        prod = products_by_sku.get(sku)
        if prod is not None:
            prod.name = value.get("name", prod.name)
            prod.category = value.get("category", prod.category)
            for key in ("unit_cost_minor", "stock_on_hand", "lead_time_days"):
                if key in value:  # versions from files without the column leave it as it is
                    setattr(prod, key, value[key])
            counts["restored"] += 1
    db.flush()

    customer_ids: dict[str, Any] = dict(
        db.execute(
            select(Customer.external_customer_id, Customer.id).where(Customer.store_id == store.id)
        ).all()
    )
    new_customers: list[dict[str, Any]] = []
    order_updates: list[dict[str, Any]] = []
    for ext_order, value in surviving.get("order", {}).items():
        order_id = order_ids.get(ext_order)
        if order_id is None:
            continue
        ext_cust = value.get("external_customer_id")
        cust_id = None
        if ext_cust:
            cust_id = customer_ids.get(ext_cust)
            if cust_id is None:
                cust_id = customer_ids[ext_cust] = new_uuid()
                new_customers.append(
                    {"id": cust_id, "workspace_id": store.workspace_id, "store_id": store.id,
                     "external_customer_id": ext_cust}
                )
        order_updates.append(
            {
                "id": order_id,
                "customer_id": cust_id,
                "ordered_at": datetime.fromisoformat(value["ordered_at"]),
                "status": value["status"],
                "currency": value["currency"],
                **({"region": value["region"]} if "region" in value else {}),
            }
        )
    bulk_insert(db, Customer, new_customers)
    bulk_update(db, Order, order_updates)
    counts["restored"] += len(order_updates)

    item_updates: list[dict[str, Any]] = []
    for key, value in surviving.get("order_item", {}).items():
        item_id = item_ids.get(key)
        prod = products_by_sku.get(value["sku"])
        if item_id is None or prod is None:
            continue
        item_updates.append(
            {
                "id": item_id,
                "product_id": prod.id,
                "quantity": value["quantity"],
                "unit_price_minor": value["unit_price_minor"],
                "discount_minor": value["discount_minor"],
            }
        )
    bulk_update(db, OrderItem, item_updates)
    counts["restored"] += len(item_updates)

    refund_ids: dict[str, Any] = dict(
        db.execute(select(Refund.external_refund_id, Refund.id).where(Refund.store_id == store.id)).all()
    )
    refund_updates = [
        {
            "id": refund_ids[ext_ref],
            "refunded_at": datetime.fromisoformat(value["refunded_at"]),
            "amount_minor": value["amount_minor"],
            "returned_quantity": value["returned_quantity"],
        }
        for ext_ref, value in surviving.get("refund", {}).items()
        if ext_ref in refund_ids
    ]
    bulk_update(db, Refund, refund_updates)
    counts["restored"] += len(refund_updates)

    db.flush()

    # Customers no longer attached to any order are PII with no purpose: remove them.
    referenced = select(Order.customer_id).where(
        Order.store_id == store.id, Order.customer_id.is_not(None)
    )
    db.execute(
        delete(Customer)
        .where(Customer.store_id == store.id, Customer.id.not_in(referenced))
        .execution_options(**no_sync)
    )

    # This import's lineage is spent; dropping it keeps later rollbacks from resurrecting it.
    db.execute(
        delete(ImportLineage).where(ImportLineage.import_id == imp.id).execution_options(**no_sync)
    )
    db.flush()
    return counts
