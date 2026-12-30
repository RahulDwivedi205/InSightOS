from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth.deps import AuthenticatedUser, get_current_user
from app.auth.tenant import verify_store_access
from app.core.pagination import PageParams, page_params
from app.db.session import get_db
from app.jobs import service as jobs

router = APIRouter(tags=["jobs"])


@router.get("/jobs/{job_id}")
def get_job(
    job_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    job = jobs.get_job(db, job_id)
    verify_store_access(db, user.user_id, job.store_id, min_role="viewer")
    return jobs.refresh_status(db, job)


@router.get("/stores/{store_id}/jobs")
def list_store_jobs(
    store_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[PageParams, Depends(page_params)],
    job_type: Annotated[str | None, Query(alias="type", max_length=64)] = None,
    job_status: Annotated[str | None, Query(alias="status", max_length=32)] = None,
) -> dict:
    """The store's background jobs, newest first: {items, next_cursor}."""
    verify_store_access(db, user.user_id, store_id, min_role="viewer")
    items, cursor = jobs.list_store_jobs(db, store_id, page, job_type, job_status)
    return {"items": items, "next_cursor": cursor}
