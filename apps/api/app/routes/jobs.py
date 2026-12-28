from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import AuthenticatedUser, get_current_user
from app.auth.tenant import verify_store_access
from app.core.errors import AppError
from app.db.session import get_db
from app.jobs.service import fail_if_stalled, serialize_job
from app.models import Job

router = APIRouter(tags=["jobs"])


@router.get("/jobs/{job_id}")
def get_job(
    job_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    job = db.get(Job, job_id)
    if job is None:
        raise AppError(status_code=404, code="resource_not_found", message="Job not found.")
    verify_store_access(db, user.user_id, job.store_id, min_role="viewer")
    if fail_if_stalled(db, job):
        # The worker died or lost the message: tell the person now rather than leave the
        # page polling a job that will never finish.
        db.commit()
    return serialize_job(job)


@router.get("/stores/{store_id}/jobs")
def list_store_jobs(
    store_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    job_type: Annotated[str | None, Query(alias="type", max_length=64)] = None,
    job_status: Annotated[str | None, Query(alias="status", max_length=32)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict:
    verify_store_access(db, user.user_id, store_id, min_role="viewer")
    stmt = select(Job).where(Job.store_id == store_id, Job.type != "import.create")
    if job_type:
        stmt = stmt.where(Job.type == job_type)
    if job_status:
        stmt = stmt.where(Job.status == job_status)
    rows = db.execute(stmt.order_by(Job.created_at.desc()).limit(limit)).scalars().all()
    return {"items": [serialize_job(j) for j in rows]}
