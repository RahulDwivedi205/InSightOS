from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.deps import AuthenticatedUser, get_current_user
from app.auth.tenant import verify_store_access
from app.core.config import Settings, get_settings
from app.core.pagination import PageParams, page_params
from app.db.session import get_db
from app.jobs.service import request_job
from app.services.anomalies import service as anomalies

router = APIRouter(tags=["anomalies"])


class AnomalyPatch(BaseModel):
    status: str = Field(pattern="^(acknowledged|dismissed|open)$")


@router.post("/stores/{store_id}/anomalies/detect", status_code=status.HTTP_202_ACCEPTED)
def run_anomaly_detection(
    store_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Queue anomaly scoring. Poll GET /jobs/{id}; result holds detected_count."""
    ctx = verify_store_access(db, user.user_id, store_id, min_role="editor")
    return request_job(
        db, settings, workspace_id=ctx.workspace_id, store_id=store_id, job_type="anomaly.detect",
        match={}, extra={"requested_by": user.user_id},
    )


@router.get("/stores/{store_id}/anomalies")
def list_anomalies(
    store_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[PageParams, Depends(page_params)],
    status_filter: Annotated[str | None, Query(alias="status", max_length=32)] = None,
    severity: Annotated[str | None, Query(max_length=32)] = None,
    include_backfill: Annotated[bool, Query()] = True,
) -> dict:
    """The store's alerts, newest event first: {items, next_cursor}."""
    verify_store_access(db, user.user_id, store_id, min_role="viewer")
    items, cursor = anomalies.list_anomalies(
        db, store_id, page, status=status_filter, severity=severity, include_backfill=include_backfill
    )
    return {"items": items, "next_cursor": cursor}


@router.patch("/anomalies/{anomaly_id}")
def update_anomaly_status(
    anomaly_id: UUID,
    payload: AnomalyPatch,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    anomaly = anomalies.get_anomaly(db, anomaly_id)
    verify_store_access(db, user.user_id, anomaly.store_id, min_role="editor")
    return anomalies.set_status(db, anomaly, payload.status, user.user_id)
