from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Customer, Import, ImportLineage, Order, OrderItem, Product, Refund, Store
from app.services.ingestion.validator import StagedImportData
from app.services.metrics.aggregator import recompute_daily_metrics


def item_entity_key(external_order_id: str, external_line_id: str) -> str:
    """Lineage key for an order line; order IDs are unique per store, line IDs per order."""
    return f"{external_order_id}|{external_line_id}"


def order_lineage_value(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "external_order_id": row["external_order_id"],
        "ordered_at": row["ordered_at"].isoformat(),
        "status": row["status"],
        "currency": row["currency"],
        "external_customer_id": row["external_customer_id"],
    }


def refund_lineage_value(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "external_refund_id": row["external_refund_id"],
        "external_line_id": row["external_line_id"],
        "external_order_id": row["external_order_id"],
        "refunded_at": row["refunded_at"].isoformat(),
        "amount_minor": row["amount_minor"],
        "returned_quantity": row["returned_quantity"],
    }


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
    seq = 0

    def record_lineage(entity_type: str, entity_key: str, next_value: dict[str, Any]) -> None:
        # Every entity this import writes is recorded so FR-08 deletion can restore the
        # last surviving version from another active import, or remove it entirely.
        nonlocal seq
        seq += 1
        db.add(
            ImportLineage(
                workspace_id=store.workspace_id,
                store_id=store.id,
                import_id=imp.id,
                entity_type=entity_type,
                entity_key=entity_key,
                sequence=seq,
                previous_value=None,
                next_value=next_value,
            )
        )

    # 1. Upsert Products
    existing_products = {
        p.sku: p
        for p in db.execute(select(Product).where(Product.store_id == store.id)).scalars().all()
    }
    for prod_row in staged.products:
        sku = prod_row["sku"]
        existing = existing_products.get(sku)
        if existing is None:
            p = Product(
                workspace_id=store.workspace_id,
                store_id=store.id,
                sku=sku,
                name=prod_row["name"],
                category=prod_row["category"],
                active=True,
            )
            db.add(p)
            db.flush()
            existing_products[sku] = p
            seq += 1
            db.add(
                ImportLineage(
                    workspace_id=store.workspace_id,
                    store_id=store.id,
                    import_id=imp.id,
                    entity_type="product",
                    entity_key=sku,
                    sequence=seq,
                    previous_value=None,
                    next_value=prod_row,
                )
            )
        else:
            prev = {"sku": existing.sku, "name": existing.name, "category": existing.category}
            existing.name = prod_row["name"]
            existing.category = prod_row["category"]
            seq += 1
            db.add(
                ImportLineage(
                    workspace_id=store.workspace_id,
                    store_id=store.id,
                    import_id=imp.id,
                    entity_type="product",
                    entity_key=sku,
                    sequence=seq,
                    previous_value=prev,
                    next_value=prod_row,
                )
            )

    # Ensure products exist for any SKUs referenced only in order_items
    for item_row in staged.order_items:
        sku = item_row["sku"]
        if sku not in existing_products:
            p = Product(
                workspace_id=store.workspace_id,
                store_id=store.id,
                sku=sku,
                name=sku,
                category="Unknown",
                active=True,
            )
            db.add(p)
            db.flush()
            existing_products[sku] = p
            record_lineage(
                "product",
                sku,
                {"sku": sku, "name": sku, "category": "Unknown", "auto_created": True},
            )

    # 2. Upsert Customers & Orders
    existing_customers = {
        c.external_customer_id: c
        for c in db.execute(select(Customer).where(Customer.store_id == store.id)).scalars().all()
    }
    existing_orders = {
        o.external_order_id: o
        for o in db.execute(select(Order).where(Order.store_id == store.id)).scalars().all()
    }

    for order_row in staged.orders:
        ext_cust_id = order_row["external_customer_id"]
        cust_uuid = None
        if ext_cust_id:
            cust = existing_customers.get(ext_cust_id)
            if cust is None:
                cust = Customer(
                    workspace_id=store.workspace_id,
                    store_id=store.id,
                    external_customer_id=ext_cust_id,
                )
                db.add(cust)
                db.flush()
                existing_customers[ext_cust_id] = cust
            cust_uuid = cust.id

        ext_order_id = order_row["external_order_id"]
        existing_order = existing_orders.get(ext_order_id)
        if existing_order is None:
            o = Order(
                workspace_id=store.workspace_id,
                store_id=store.id,
                external_order_id=ext_order_id,
                customer_id=cust_uuid,
                ordered_at=order_row["ordered_at"],
                status=order_row["status"],
                currency=order_row["currency"],
            )
            db.add(o)
            db.flush()
            existing_orders[ext_order_id] = o
        else:
            existing_order.customer_id = cust_uuid
            existing_order.ordered_at = order_row["ordered_at"]
            existing_order.status = order_row["status"]
            existing_order.currency = order_row["currency"]
        record_lineage("order", ext_order_id, order_lineage_value(order_row))

    # 3. Upsert Order Items
    existing_items = {
        (it.order_id, it.external_line_id): it
        for it in db.execute(select(OrderItem).where(OrderItem.store_id == store.id)).scalars().all()
    }

    for item_row in staged.order_items:
        order = existing_orders.get(item_row["external_order_id"])
        product = existing_products.get(item_row["sku"])
        if order is None or product is None:
            continue
        key = (order.id, item_row["external_line_id"])
        existing_item = existing_items.get(key)
        if existing_item is None:
            it = OrderItem(
                workspace_id=store.workspace_id,
                store_id=store.id,
                order_id=order.id,
                product_id=product.id,
                external_line_id=item_row["external_line_id"],
                quantity=item_row["quantity"],
                unit_price_minor=item_row["unit_price_minor"],
                discount_minor=item_row["discount_minor"],
            )
            db.add(it)
            db.flush()
            existing_items[key] = it
        else:
            existing_item.product_id = product.id
            existing_item.quantity = item_row["quantity"]
            existing_item.unit_price_minor = item_row["unit_price_minor"]
            existing_item.discount_minor = item_row["discount_minor"]
        record_lineage(
            "order_item",
            item_entity_key(item_row["external_order_id"], item_row["external_line_id"]),
            dict(item_row),
        )

    # 4. Upsert Refunds
    existing_refunds = {
        r.external_refund_id: r
        for r in db.execute(select(Refund).where(Refund.store_id == store.id)).scalars().all()
    }

    for ref_row in staged.refunds:
        order = existing_orders.get(ref_row["external_order_id"])
        if order is None:
            continue
        item = existing_items.get((order.id, ref_row["external_line_id"]))
        if item is None:
            continue
        ext_ref_id = ref_row["external_refund_id"]
        existing_ref = existing_refunds.get(ext_ref_id)
        if existing_ref is None:
            r = Refund(
                workspace_id=store.workspace_id,
                store_id=store.id,
                item_id=item.id,
                external_refund_id=ext_ref_id,
                refunded_at=ref_row["refunded_at"],
                amount_minor=ref_row["amount_minor"],
                returned_quantity=ref_row["returned_quantity"],
            )
            db.add(r)
            existing_refunds[ext_ref_id] = r
        else:
            existing_ref.refunded_at = ref_row["refunded_at"]
            existing_ref.amount_minor = ref_row["amount_minor"]
            existing_ref.returned_quantity = ref_row["returned_quantity"]
        record_lineage("refund", ext_ref_id, refund_lineage_value(ref_row))

    # 5. Update Store data_version & recompute daily_metrics
    db.flush()
    store.data_version = new_version
    recompute_daily_metrics(db, store, new_version)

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
    db.refresh(imp)
    return imp
