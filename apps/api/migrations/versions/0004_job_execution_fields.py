"""Job execution fields for the background worker

Revision ID: 0004_job_execution_fields
Revises: 0003_rls_membership_policies
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_job_execution_fields"
down_revision: str | Sequence[str] | None = "0003_rls_membership_policies"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("payload", sa.JSON(), nullable=False, server_default="{}"))
    op.alter_column("jobs", "payload", server_default=None)
    op.add_column("jobs", sa.Column("result", sa.JSON(), nullable=True))
    op.add_column("jobs", sa.Column("error_message", sa.Text(), nullable=True))
    op.add_column("jobs", sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"))
    op.alter_column("jobs", "attempts", server_default=None)
    op.add_column("jobs", sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"))
    op.alter_column("jobs", "max_attempts", server_default=None)
    op.add_column("jobs", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("jobs", sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint("ck_jobs_progress", "jobs", "progress BETWEEN 0 AND 100")
    op.create_check_constraint("ck_jobs_attempts", "jobs", "attempts >= 0 AND max_attempts >= 1")
    op.create_index("ix_jobs_store_created", "jobs", ["store_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_jobs_store_created", table_name="jobs")
    op.drop_constraint("ck_jobs_attempts", "jobs", type_="check")
    op.drop_constraint("ck_jobs_progress", "jobs", type_="check")
    for col in ("finished_at", "started_at", "max_attempts", "attempts", "error_message", "result", "payload"):
        op.drop_column("jobs", col)
