from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.supabase import AuthenticatedUser, get_current_user
from app.auth.tenant import verify_store_access
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.db.session import get_db
from app.jobs.service import create_job, dispatch, find_active_job, serialize_job
from app.models import Anomaly, AuditEvent

router = APIRouter(tags=["anomalies"])


class AnomalyPatch(BaseModel):
    status: str = Field(pattern="^(acknowledged|dismissed|open)$")


def _serialize_anomaly(a: Anomaly) -> dict:
    return {
        "id": str(a.id),
        "event_date": a.event_date.isoformat(),
        "scope_type": a.scope_type,
        "scope_key": a.scope_key,
        "metric": a.metric,
        "observed": a.observed,
        "expected": a.expected,
        "score": a.score,
        "severity": a.severity,
        "status": a.status,
        "evidence": a.evidence,
        "is_backfill": a.is_backfill,
    }


@router.post("/stores/{store_id}/anomalies/detect", status_code=status.HTTP_202_ACCEPTED)
def run_anomaly_detection(
    store_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Queue anomaly scoring. Poll GET /jobs/{id}; result holds detected_count."""
    ctx = verify_store_access(db, user.user_id, store_id, min_role="editor")
    active = find_active_job(db, store_id, "anomaly.detect")
    if active is not None:
        return serialize_job(active)
    job = create_job(
        db,
        workspace_id=ctx.workspace_id,
        store_id=store_id,
        job_type="anomaly.detect",
        payload={"requested_by": user.user_id},
    )
    db.commit()
    dispatch(db, job, settings)
    db.refresh(job)
    return serialize_job(job)


@router.get("/stores/{store_id}/anomalies")
def list_anomalies(
    store_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    severity: Annotated[str | None, Query()] = None,
    include_backfill: Annotated[bool, Query()] = True,
) -> dict:
    verify_store_access(db, user.user_id, store_id, min_role="viewer")

    stmt = select(Anomaly).where(Anomaly.store_id == store_id)
    if not include_backfill:
        stmt = stmt.where(Anomaly.is_backfill.is_(False))
    if status_filter:
        stmt = stmt.where(Anomaly.status == status_filter)
    if severity:
        stmt = stmt.where(Anomaly.severity == severity)
    stmt = stmt.order_by(Anomaly.event_date.desc())

    rows = db.execute(stmt).scalars().all()
    return {"items": [_serialize_anomaly(a) for a in rows]}


@router.patch("/anomalies/{anomaly_id}")
def update_anomaly_status(
    anomaly_id: UUID,
    payload: AnomalyPatch,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    anomaly = db.get(Anomaly, anomaly_id)
    if anomaly is None:
        raise AppError(status_code=404, code="resource_not_found", message="Anomaly not found.")
    verify_store_access(db, user.user_id, anomaly.store_id, min_role="editor")

    anomaly.status = payload.status
    db.add(
        AuditEvent(
            workspace_id=anomaly.workspace_id,
            actor_id=user.user_id,
            action="anomaly.updated",
            target_type="anomaly",
            target_id=str(anomaly.id),
            metadata_json={"status": payload.status},
        )
    )
    db.commit()
    db.refresh(anomaly)
    return _serialize_anomaly(anomaly)
