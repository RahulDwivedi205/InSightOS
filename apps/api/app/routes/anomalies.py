from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.supabase import AuthenticatedUser, get_current_user
from app.auth.tenant import verify_store_access
from app.core.errors import AppError
from app.db.session import get_db
from app.models import Anomaly, AuditEvent, Store
from app.services.anomalies.detector import detect_store_anomalies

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
    }


@router.post("/stores/{store_id}/anomalies/detect", status_code=status.HTTP_201_CREATED)
def run_anomaly_detection(
    store_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    verify_store_access(db, user.user_id, store_id, min_role="editor")
    store = db.get(Store, store_id)
    assert store is not None

    created = detect_store_anomalies(db, store)
    return {
        "detected_count": len(created),
        "anomalies": [_serialize_anomaly(a) for a in created],
    }


@router.get("/stores/{store_id}/anomalies")
def list_anomalies(
    store_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    severity: Annotated[str | None, Query()] = None,
) -> dict:
    verify_store_access(db, user.user_id, store_id, min_role="viewer")

    stmt = select(Anomaly).where(Anomaly.store_id == store_id)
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
