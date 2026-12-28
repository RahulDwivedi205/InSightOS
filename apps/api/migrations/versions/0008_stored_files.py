"""Files in Postgres (STORAGE_BACKEND=database) so the API and worker need no shared disk.

Revision ID: 0008_stored_files
Revises: 0007_email_tokens
"""

import sqlalchemy as sa
from alembic import op

revision = "0008_stored_files"
down_revision = "0007_email_tokens"
branch_labels = None
depends_on = None

# Same predicate as every tenant table (0003): the bound workspace, or the user's live workspaces.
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
    op.create_table(
        "stored_files",
        sa.Column("key", sa.String(length=512), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_index("ix_stored_files_workspace", "stored_files", ["workspace_id"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE stored_files ENABLE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE stored_files FORCE ROW LEVEL SECURITY;")
        op.execute(
            "CREATE POLICY tenant_isolation_stored_files ON stored_files "
            f"USING ({_PREDICATE}) WITH CHECK ({_PREDICATE});"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS tenant_isolation_stored_files ON stored_files;")
    op.drop_index("ix_stored_files_workspace", table_name="stored_files")
    op.drop_table("stored_files")
