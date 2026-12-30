import shutil
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.auth.deps import AuthenticatedUser, get_current_user
from app.auth.tenant import verify_store_access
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
)
from app.services import filestore
from app.services.ingestion.rollback import rollback_import
from app.services.ingestion.storage import get_import_dir
from app.services.metrics.aggregator import recompute_daily_metrics

router = APIRouter(tags=["settings"])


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
