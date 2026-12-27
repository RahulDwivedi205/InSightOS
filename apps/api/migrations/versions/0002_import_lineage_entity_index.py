"""Index import_lineage by entity for FR-08 import rollback

Revision ID: 0002_import_lineage_entity_index
Revises: 0001_initial_schema_and_rls
Create Date: 2026-12-27
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002_import_lineage_entity_index"
down_revision: str | Sequence[str] | None = "0001_initial_schema_and_rls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # IF NOT EXISTS: 0001 builds tables from the live models, so a fresh database
    # already has this index by the time 0002 runs.
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_import_lineage_entity "
        "ON import_lineage (store_id, entity_type, entity_key)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_import_lineage_entity")
