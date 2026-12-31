"""Business analytics inputs, customer scores and the guest demo.

- products.unit_cost_minor / stock_on_hand / lead_time_days and orders.region: optional CSV
  columns. Profit, margins, inventory advice and regional figures appear only where present.
- daily_metrics.cost_minor / costed_net_minor / returned_units: cost of goods for costed lines
  and the net sales of those same lines (like-for-like margins), and units returned.
- customer_scores: RFM figures, segment and churn probability per customer from the latest
  segmentation/churn run. Tenant-scoped under RLS like every tenant table.
- workspaces.is_demo, users.is_guest / guest_expires_at: the shared read-only demo workspace
  and the short-lived guest accounts that view it.

Revision ID: 0011_analytics_and_demo
Revises: 0010_invites_locking_ratelimits
"""

import sqlalchemy as sa
from alembic import op

revision = "0011_analytics_and_demo"
down_revision = "0010_invites_locking_ratelimits"
branch_labels = None
depends_on = None

_PREDICATE = """
    workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
    OR workspace_id IN (
        SELECT m.workspace_id
        FROM memberships m
        JOIN workspaces w ON w.id = m.workspace_id
        WHERE m.user_id = NULLIF(current_setting('app.current_user_id', true), '')
          AND w.deleted_at IS NULL
    )
"""


def upgrade() -> None:
    op.add_column("workspaces", sa.Column("is_demo", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("users", sa.Column("is_guest", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("users", sa.Column("guest_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_users_guest_expires", "users", ["guest_expires_at"])

    op.add_column("orders", sa.Column("region", sa.String(length=64), nullable=True))
    op.add_column("products", sa.Column("unit_cost_minor", sa.BigInteger(), nullable=True))
    op.add_column("products", sa.Column("stock_on_hand", sa.Integer(), nullable=True))
    op.add_column("products", sa.Column("lead_time_days", sa.Integer(), nullable=True))
    op.create_check_constraint("ck_products_cost_nonneg", "products", "unit_cost_minor IS NULL OR unit_cost_minor >= 0")
    op.create_check_constraint("ck_products_stock_nonneg", "products", "stock_on_hand IS NULL OR stock_on_hand >= 0")
    op.create_check_constraint("ck_products_lead_nonneg", "products", "lead_time_days IS NULL OR lead_time_days >= 0")

    for col, kind in (("cost_minor", sa.BigInteger()), ("costed_net_minor", sa.BigInteger()),
                      ("returned_units", sa.Integer())):
        op.add_column("daily_metrics", sa.Column(col, kind, server_default="0", nullable=False))

    op.create_table(
        "customer_scores",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("external_customer_id", sa.String(length=128), nullable=False),
        sa.Column("recency_days", sa.Integer(), nullable=False),
        sa.Column("frequency", sa.Integer(), nullable=False),
        sa.Column("monetary_minor", sa.BigInteger(), nullable=False),
        sa.Column("first_order_date", sa.Date(), nullable=False),
        sa.Column("last_order_date", sa.Date(), nullable=False),
        sa.Column("rfm_code", sa.String(length=3), nullable=False),
        sa.Column("segment", sa.String(length=32), nullable=False),
        sa.Column("cluster", sa.Integer(), nullable=True),
        sa.Column("churn_probability", sa.Float(), nullable=True),
        sa.Column("risk_factors", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id", "store_id", "run_id"],
            ["model_runs.workspace_id", "model_runs.store_id", "model_runs.id"],
            ondelete="CASCADE",
            name="fk_customer_scores_run",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_customer_scores_run_segment", "customer_scores", ["run_id", "segment"])
    op.create_index("ix_customer_scores_run_churn", "customer_scores", ["run_id", "churn_probability"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE customer_scores ENABLE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE customer_scores FORCE ROW LEVEL SECURITY;")
        op.execute(
            "CREATE POLICY tenant_isolation_customer_scores ON customer_scores "
            f"USING ({_PREDICATE}) WITH CHECK ({_PREDICATE});"
        )


def downgrade() -> None:
    op.drop_index("ix_customer_scores_run_churn", table_name="customer_scores")
    op.drop_index("ix_customer_scores_run_segment", table_name="customer_scores")
    op.drop_table("customer_scores")  # drops its policy too
    for col in ("returned_units", "costed_net_minor", "cost_minor"):
        op.drop_column("daily_metrics", col)
    for name in ("ck_products_lead_nonneg", "ck_products_stock_nonneg", "ck_products_cost_nonneg"):
        op.drop_constraint(name, "products", type_="check")
    for col in ("lead_time_days", "stock_on_hand", "unit_cost_minor"):
        op.drop_column("products", col)
    op.drop_column("orders", "region")
    op.drop_index("ix_users_guest_expires", table_name="users")
    op.drop_column("users", "guest_expires_at")
    op.drop_column("users", "is_guest")
    op.drop_column("workspaces", "is_demo")
