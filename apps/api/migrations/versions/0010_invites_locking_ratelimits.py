"""Workspace invitations, optimistic locking on stores, and database-backed rate limits.

- stores.version / stores.updated_at: a store edit must name the version it read; a stale
  edit is refused (409) instead of silently overwriting someone else's change.
- invitations: owners invite people by email as editor or viewer. Tenant-scoped under RLS;
  the invitee (not yet a member) may also see invitations addressed to their own email.
- rate_limit_counters: fixed-window counters so sign-in limits hold when Redis is down.
  Not tenant data (keys are IPs and email addresses), so no RLS.

Revision ID: 0010_invites_locking_ratelimits
Revises: 0009_fk_lookup_indexes
"""

import sqlalchemy as sa
from alembic import op

revision = "0010_invites_locking_ratelimits"
down_revision = "0009_fk_lookup_indexes"
branch_labels = None
depends_on = None

_WORKSPACE_CTX = "NULLIF(current_setting('app.current_workspace_id', true), '')::uuid"
_CURRENT_USER = "NULLIF(current_setting('app.current_user_id', true), '')"
_INVITATION_PREDICATE = f"""
    workspace_id = {_WORKSPACE_CTX}
    OR workspace_id IN (
        SELECT m.workspace_id
        FROM memberships m
        JOIN workspaces w ON w.id = m.workspace_id
        WHERE m.user_id = {_CURRENT_USER}
          AND w.deleted_at IS NULL
    )
    OR lower(email) = (SELECT lower(u.email) FROM users u WHERE u.id = {_CURRENT_USER})
"""


def upgrade() -> None:
    op.add_column("stores", sa.Column("version", sa.Integer(), server_default="1", nullable=False))
    op.add_column("stores", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint("ck_stores_version_positive", "stores", "version >= 1")

    op.create_table(
        "invitations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("invited_by", sa.String(length=128), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('editor', 'viewer')", name="ck_invitations_role"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["invited_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_invitations_workspace", "invitations", ["workspace_id", "created_at"])
    op.create_index("ix_invitations_email", "invitations", ["email"])

    op.create_table(
        "rate_limit_counters",
        sa.Column("key", sa.String(length=255), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("reset_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_index("ix_rate_limit_counters_reset_at", "rate_limit_counters", ["reset_at"])

    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE invitations ENABLE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE invitations FORCE ROW LEVEL SECURITY;")
        op.execute(
            "CREATE POLICY tenant_isolation_invitations ON invitations "
            f"USING ({_INVITATION_PREDICATE}) WITH CHECK ({_INVITATION_PREDICATE});"
        )


def downgrade() -> None:
    op.drop_index("ix_rate_limit_counters_reset_at", table_name="rate_limit_counters")
    op.drop_table("rate_limit_counters")
    op.drop_index("ix_invitations_email", table_name="invitations")
    op.drop_index("ix_invitations_workspace", table_name="invitations")
    op.drop_table("invitations")  # drops its policy too
    op.drop_constraint("ck_stores_version_positive", "stores", type_="check")
    op.drop_column("stores", "updated_at")
    op.drop_column("stores", "version")
