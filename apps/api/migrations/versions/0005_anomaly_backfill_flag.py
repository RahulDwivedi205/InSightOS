"""Label anomalies found by scanning history after the fact (FR-05).

Revision ID: 0005_anomaly_backfill_flag
Revises: 0004_job_execution_fields
"""

import sqlalchemy as sa
from alembic import op

revision = "0005_anomaly_backfill_flag"
down_revision = "0004_job_execution_fields"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "anomalies",
        sa.Column("is_backfill", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("anomalies", "is_backfill")
