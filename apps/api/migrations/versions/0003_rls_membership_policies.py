"""RLS: admit rows by explicit workspace context or the current user's live memberships

Revision ID: 0003_rls_membership_policies
Revises: 0002_import_lineage_entity_index
Create Date: 2026-12-27

0001's policies only admitted rows matching app.current_workspace_id. Routes that look a
resource up by id (imports, anomalies, chat, jobs) must read it before they know its
workspace, so under the non-superuser app role they could never find anything. The API now
binds app.current_user_id after verifying the JWT; rows are visible when they belong to a
non-deleted workspace the user is a member of. Workers, which have no user, keep using the
explicit workspace context.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003_rls_membership_policies"
down_revision: str | Sequence[str] | None = "0002_import_lineage_entity_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TENANT_SCOPED_TABLES = [
    "stores", "imports", "import_lineage", "customers", "products", "orders", "order_items",
    "refunds", "daily_metrics", "model_runs", "forecasts", "anomalies", "jobs",
    "chat_sessions", "chat_messages", "feedback", "audit_events",
]  # fmt: skip

_WORKSPACE_CTX = "NULLIF(current_setting('app.current_workspace_id', true), '')::uuid"
_TENANT_PREDICATE = f"""
    workspace_id = {_WORKSPACE_CTX}
    OR workspace_id IN (
        SELECT m.workspace_id
        FROM memberships m
        JOIN workspaces w ON w.id = m.workspace_id
        WHERE m.user_id = NULLIF(current_setting('app.current_user_id', true), '')
          AND w.deleted_at IS NULL
    )
"""
_LEGACY_PREDICATE = f"workspace_id = {_WORKSPACE_CTX}"


def _replace_policies(predicate: str) -> None:
    for table in TENANT_SCOPED_TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation_{table} ON {table};")
        op.execute(
            f"CREATE POLICY tenant_isolation_{table} ON {table} "
            f"USING ({predicate}) WITH CHECK ({predicate});"
        )


def upgrade() -> None:
    op.create_index("ix_memberships_user", "memberships", ["user_id"])
    if op.get_bind().dialect.name == "postgresql":
        _replace_policies(_TENANT_PREDICATE)


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        _replace_policies(_LEGACY_PREDICATE)
    op.drop_index("ix_memberships_user", table_name="memberships")
