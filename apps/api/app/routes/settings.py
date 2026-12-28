import shutil
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.auth.deps import AuthenticatedUser, get_current_user
from app.auth.tenant import verify_store_access, verify_workspace_access
from app.core.errors import AppError
from app.db.session import get_db
from app.jobs.service import recover_import_state
from app.models import (
    Anomaly,
    AuditEvent,
    Forecast,
    Import,
    ModelRun,
    Store,
    Workspace,
)
from app.services import filestore
from app.services.ingestion.rollback import rollback_import
from app.services.ingestion.storage import get_import_dir
from app.services.metrics.aggregator import recompute_daily_metrics

router = APIRouter(tags=["settings"])


class StoreUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, v: str | None) -> str | None:
        if v is None:
            return None
        try:
            ZoneInfo(v)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Invalid IANA timezone: {v}") from exc
        return v


@router.patch("/stores/{store_id}")
def update_store_settings(
    store_id: UUID,
    payload: StoreUpdate,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    verify_store_access(db, user.user_id, store_id, min_role="editor")
    store = db.get(Store, store_id)
    assert store is not None

    tz_changed = payload.timezone is not None and payload.timezone != store.timezone
    if payload.name is not None:
        store.name = payload.name.strip()
    if payload.timezone is not None:
        store.timezone = payload.timezone

    if tz_changed and store.data_version > 0:
        store.data_version += 1
        recompute_daily_metrics(db, store, store.data_version)

    db.add(
        AuditEvent(
            workspace_id=store.workspace_id,
            actor_id=user.user_id,
            action="store.updated",
            target_type="store",
            target_id=str(store.id),
            metadata_json={"name": store.name, "timezone": store.timezone, "data_version": store.data_version},
        )
    )
    db.commit()
    db.refresh(store)
    return {
        "id": str(store.id),
        "workspace_id": str(store.workspace_id),
        "name": store.name,
        "currency": store.currency,
        "timezone": store.timezone,
        "data_version": store.data_version,
    }


@router.delete("/imports/{import_id}")
def delete_import(
    import_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    imp = db.get(Import, import_id)
    if imp is None:
        raise AppError(status_code=404, code="resource_not_found", message="Import not found.")
    verify_store_access(db, user.user_id, imp.store_id, min_role="owner")
    store = db.get(Store, imp.store_id)
    assert store is not None

    if imp.status == "canceled":
        # Idempotent: a repeated delete changes nothing.
        return {"status": "deleted", "import_id": str(imp.id), "data_version": store.data_version}
    recover_import_state(db, imp)
    if imp.status in ("validating", "queued", "processing"):
        raise AppError(
            status_code=409,
            code="import_in_progress",
            message="This import is being processed. Delete it once processing finishes.",
        )

    rollback_counts = {"deleted": 0, "restored": 0}
    if imp.status == "succeeded":
        rollback_counts = rollback_import(db, imp, store)
        imp.status = "canceled"
        db.flush()
        store.data_version += 1
        recompute_daily_metrics(db, store, store.data_version)

        # Predictions and open alerts were computed from data that no longer exists.
        run_ids = select(ModelRun.id).where(ModelRun.store_id == store.id)
        db.execute(delete(Forecast).where(Forecast.run_id.in_(run_ids)))
        db.execute(
            delete(Anomaly).where(Anomaly.store_id == store.id, Anomaly.status == "open")
        )
    else:
        # Never committed: nothing to roll back.
        imp.status = "canceled"

    db.add(
        AuditEvent(
            workspace_id=store.workspace_id,
            actor_id=user.user_id,
            action="import.deleted",
            target_type="import",
            target_id=str(imp.id),
            metadata_json={"new_data_version": store.data_version, **rollback_counts},
        )
    )
    filestore.delete_prefix(db, filestore.import_prefix(imp.workspace_id, imp.store_id, imp.id))
    db.commit()

    # Raw upload files are no longer needed once the import is removed.
    shutil.rmtree(
        get_import_dir(imp.workspace_id, imp.store_id, imp.id, create=False), ignore_errors=True
    )
    return {
        "status": "deleted",
        "import_id": str(imp.id),
        "data_version": store.data_version,
        **rollback_counts,
    }


@router.delete("/workspaces/{workspace_id}", status_code=status.HTTP_200_OK)
def delete_workspace(
    workspace_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    verify_workspace_access(db, user.user_id, workspace_id, min_role="owner")
    ws = db.get(Workspace, workspace_id)
    assert ws is not None

    ws.deleted_at = datetime.now(UTC)
    db.add(
        AuditEvent(
            workspace_id=ws.id,
            actor_id=user.user_id,
            action="workspace.deleted",
            target_type="workspace",
            target_id=str(ws.id),
            metadata_json={"name": ws.name},
        )
    )
    db.commit()
    return {"status": "deleted", "workspace_id": str(ws.id)}
