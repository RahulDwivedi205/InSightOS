"""Initial schema and PostgreSQL RLS policies

Revision ID: 0001_initial_schema_and_rls
Revises:
Create Date: 2026-12-26
"""

from collections.abc import Sequence

from alembic import op

from app.models import Base

revision: str = "0001_initial_schema_and_rls"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TENANT_SCOPED_TABLES = [
    "stores",
    "imports",
    "import_lineage",
    "customers",
    "products",
    "orders",
    "order_items",
    "refunds",
    "daily_metrics",
    "model_runs",
    "forecasts",
    "anomalies",
    "jobs",
    "chat_sessions",
    "chat_messages",
    "feedback",
    "audit_events",
]


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)

    if bind.dialect.name == "postgresql":
        for table in TENANT_SCOPED_TABLES:
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
            op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
            op.execute(
                f"""
                CREATE POLICY tenant_isolation_{table} ON {table}
                USING (
                    workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
                )
                WITH CHECK (
                    workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
                );
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table in TENANT_SCOPED_TABLES:
            op.execute(f"DROP POLICY IF EXISTS tenant_isolation_{table} ON {table};")
            op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")
    Base.metadata.drop_all(bind=bind)
