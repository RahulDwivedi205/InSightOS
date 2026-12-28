"""Indexes matching the composite foreign keys that cascade on delete.

Postgres checks a foreign key with a generic plan for every deleted parent row. Without an
index on exactly (workspace_id, store_id, <parent>_id) it chose the tenant id index and
scanned the whole store per row: deleting a 100k-line import took 50 s, nearly all of it
in the order_items check for deleted orders.

Revision ID: 0009_fk_lookup_indexes
Revises: 0008_stored_files
"""

from alembic import op

revision = "0009_fk_lookup_indexes"
down_revision = "0008_stored_files"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_order_items_tenant_order", "order_items", ["workspace_id", "store_id", "order_id"])
    op.create_index("ix_orders_tenant_customer", "orders", ["workspace_id", "store_id", "customer_id"])


def downgrade() -> None:
    op.drop_index("ix_orders_tenant_customer", table_name="orders")
    op.drop_index("ix_order_items_tenant_order", table_name="order_items")
