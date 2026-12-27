from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth.supabase import AuthenticatedUser, get_current_user
from app.auth.tenant import verify_store_access
from app.core.errors import AppError
from app.db.session import get_db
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
    return {
        "id": str(job.id),
        "workspace_id": str(job.workspace_id),
        "store_id": str(job.store_id),
        "type": job.type,
        "status": job.status,
        "progress": job.progress,
        "idempotency_key": job.idempotency_key,
        "error_code": job.error_code,
        "created_at": job.created_at.isoformat(),
        "updated_at": job.updated_at.isoformat(),
    }
