"""Anomaly alerts: listing with filters, and the acknowledge/dismiss workflow."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.pagination import PageParams, paginate
from app.models import Anomaly
from app.services import audit


def serialize(a: Anomaly) -> dict:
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


def list_anomalies(
    db: Session,
    store_id: UUID,
    page: PageParams,
    *,
    status: str | None = None,
    severity: str | None = None,
    include_backfill: bool = True,
) -> tuple[list[dict], str | None]:
    """Newest event first."""
    stmt = select(Anomaly).where(Anomaly.store_id == store_id)
    if not include_backfill:
        stmt = stmt.where(Anomaly.is_backfill.is_(False))
    if status:
        stmt = stmt.where(Anomaly.status == status)
    if severity:
        stmt = stmt.where(Anomaly.severity == severity)
    rows, cursor = paginate(db, stmt, page, sort=Anomaly.event_date, id_col=Anomaly.id)
    return [serialize(a) for a in rows], cursor


def get_anomaly(db: Session, anomaly_id: UUID) -> Anomaly:
    anomaly = db.get(Anomaly, anomaly_id)
    if anomaly is None:
        raise AppError(status_code=404, code="resource_not_found", message="Anomaly not found.")
    return anomaly


def set_status(db: Session, anomaly: Anomaly, status: str, actor_id: str) -> dict:
    anomaly.status = status
    audit.record(db, anomaly.workspace_id, actor_id, "anomaly.updated", "anomaly", anomaly.id, {"status": status})
    db.commit()
    db.refresh(anomaly)
    return serialize(anomaly)
