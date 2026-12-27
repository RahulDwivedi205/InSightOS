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

_IN_CHUNK = 5000


def _chunks(values: Iterable[str]) -> Iterable[list[str]]:
    buf: list[str] = []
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


def _get_or_create_customer(
    db: Session, store: Store, cache: dict[str, Customer], external_id: str | None
) -> Customer | None:
    if not external_id:
        return None
    cust = cache.get(external_id)
    if cust is None:
        cust = Customer(
            workspace_id=store.workspace_id, store_id=store.id, external_customer_id=external_id
        )
        db.add(cust)
        db.flush()
        cache[external_id] = cust
    return cust


def rollback_import(db: Session, imp: Import, store: Store) -> dict[str, int]:
    """Undo an import's writes. Caller commits, bumps data_version and recomputes aggregates."""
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

    orders_by_ext = {
        o.external_order_id: o
        for o in db.execute(select(Order).where(Order.store_id == store.id)).scalars().all()
    }
    products_by_sku = {
        p.sku: p
        for p in db.execute(select(Product).where(Product.store_id == store.id)).scalars().all()
    }

    def find_item(ext_order_id: str, ext_line_id: str) -> OrderItem | None:
        order = orders_by_ext.get(ext_order_id)
        if order is None:
            return None
        return db.execute(
            select(OrderItem).where(
                OrderItem.order_id == order.id, OrderItem.external_line_id == ext_line_id
            )
        ).scalar_one_or_none()

    counts = {"deleted": 0, "restored": 0}

    # Pass 1: delete entities with no surviving version, children before parents.
    for ext_ref in keys_by_type.get("refund", set()) - surviving.get("refund", {}).keys():
        res = db.execute(
            delete(Refund).where(Refund.store_id == store.id, Refund.external_refund_id == ext_ref)
        )
        counts["deleted"] += res.rowcount or 0

    for key in keys_by_type.get("order_item", set()) - surviving.get("order_item", {}).keys():
        ext_order, ext_line = key.split("|", 1)
        item = find_item(ext_order, ext_line)
        if item is not None:
            # Refunds attached to this line from other imports cannot stand without it.
            db.execute(delete(Refund).where(Refund.item_id == item.id))
            db.delete(item)
            counts["deleted"] += 1
    db.flush()

    for ext_order in keys_by_type.get("order", set()) - surviving.get("order", {}).keys():
        order = orders_by_ext.pop(ext_order, None)
        if order is not None:
            item_ids = select(OrderItem.id).where(OrderItem.order_id == order.id)
            db.execute(delete(Refund).where(Refund.item_id.in_(item_ids)))
            db.execute(delete(OrderItem).where(OrderItem.order_id == order.id))
            db.delete(order)
            counts["deleted"] += 1
    db.flush()

    for sku in keys_by_type.get("product", set()) - surviving.get("product", {}).keys():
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
            counts["restored"] += 1

    customers = {
        c.external_customer_id: c
        for c in db.execute(select(Customer).where(Customer.store_id == store.id)).scalars().all()
    }
    for ext_order, value in surviving.get("order", {}).items():
        order = orders_by_ext.get(ext_order)
        if order is None:
            continue
        cust = _get_or_create_customer(db, store, customers, value.get("external_customer_id"))
        order.customer_id = cust.id if cust else None
        order.ordered_at = datetime.fromisoformat(value["ordered_at"])
        order.status = value["status"]
        order.currency = value["currency"]
        counts["restored"] += 1

    for key, value in surviving.get("order_item", {}).items():
        ext_order, ext_line = key.split("|", 1)
        item = find_item(ext_order, ext_line)
        prod = products_by_sku.get(value["sku"])
        if item is None or prod is None:
            continue
        item.product_id = prod.id
        item.quantity = value["quantity"]
        item.unit_price_minor = value["unit_price_minor"]
        item.discount_minor = value["discount_minor"]
        counts["restored"] += 1

    for ext_ref, value in surviving.get("refund", {}).items():
        ref = db.execute(
            select(Refund).where(Refund.store_id == store.id, Refund.external_refund_id == ext_ref)
        ).scalar_one_or_none()
        if ref is None:
            continue
        ref.refunded_at = datetime.fromisoformat(value["refunded_at"])
        ref.amount_minor = value["amount_minor"]
        ref.returned_quantity = value["returned_quantity"]
        counts["restored"] += 1

    db.flush()

    # Customers no longer attached to any order are PII with no purpose: remove them.
    referenced = select(Order.customer_id).where(
        Order.store_id == store.id, Order.customer_id.is_not(None)
    )
    db.execute(
        delete(Customer).where(Customer.store_id == store.id, Customer.id.not_in(referenced))
    )

    # This import's lineage is spent; dropping it keeps later rollbacks from resurrecting it.
    db.execute(delete(ImportLineage).where(ImportLineage.import_id == imp.id))
    db.flush()
    return counts
