from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.models import AuditEvent


def record(
    db: Session,
    workspace_id: UUID,
    actor_id: str | None,
    action: str,
    target_type: str,
    target_id: object,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Add an audit event to the session; it is saved with the caller's commit."""
    db.add(
        AuditEvent(
            workspace_id=workspace_id,
            actor_id=actor_id,
            action=action,
            target_type=target_type,
            target_id=str(target_id),
            metadata_json=metadata or {},
        )
    )
