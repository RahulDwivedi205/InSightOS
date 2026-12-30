"""The import workflow: create an import, receive its files (whole or in parts), validate,
commit, list, delete, and the bundled demo dataset. Routes handle HTTP (streams, status
codes, headers) and access checks; everything that touches the database is here."""

import hashlib
import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.auth.tenant import TenantContext
from app.core.config import Settings
from app.core.errors import AppError
from app.core.pagination import PageParams, paginate
from app.jobs.service import (
    create_job,
    dispatch,
    dispatch_followup,
    find_active_job,
    recover_import_state,
    serialize_job,
)
from app.models import Anomaly, Forecast, Import, Job, ModelRun, Store
from app.schemas.imports import ImportCreate, ImportOut
from app.services import audit, filestore
from app.services.ingestion.committer import commit_staged_import
from app.services.ingestion.rollback import rollback_import
from app.services.ingestion.storage import (
    ALLOWED_KINDS,
    get_import_dir,
    persist_upload,
    save_quarantine_file,
)
from app.services.ingestion.validator import validate_import_files
from app.services.metrics.aggregator import recompute_daily_metrics

DEMO_FIXTURE_DIR = Path(__file__).resolve().parents[2] / "demo_data" / "mini_store"
# States in which the staged files may still change and be (re)validated.
REVALIDATABLE = {"awaiting_upload", "awaiting_confirmation", "failed"}


def job_response(imp: Import, job: Job | None) -> dict[str, Any]:
    return {
        "import": ImportOut.model_validate(imp).model_dump(mode="json"),
        "job": serialize_job(job) if job is not None else None,
    }


def get_import(db: Session, import_id: UUID) -> Import:
    imp = db.get(Import, import_id)
    if imp is None:
        raise AppError(status_code=404, code="resource_not_found", message="Import not found.")
    return imp


def prepare_for_action(db: Session, imp: Import) -> None:
    """Before acting on an import, never block on a job that will not finish."""
    recover_import_state(db, imp)


def list_imports(db: Session, store_id: UUID, page: PageParams) -> tuple[list[ImportOut], str | None]:
    """The store's imports (deleted ones left out), newest first."""
    stmt = select(Import).where(Import.store_id == store_id, Import.status != "canceled")
    rows, cursor = paginate(db, stmt, page, sort=Import.created_at, id_col=Import.id)
    return [ImportOut.model_validate(r) for r in rows], cursor


# --- creating ------------------------------------------------------------------------------


def _request_hash(store_id: UUID, payload: ImportCreate) -> str:
    body = json.dumps({"store_id": str(store_id), **payload.model_dump(mode="json")}, sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()


def create_import(
    db: Session, ctx: TenantContext, store_id: UUID, payload: ImportCreate, idempotency_key: str | None
) -> tuple[ImportOut, bool]:
    """Create an import awaiting its files. Returns (import, replayed): a retry with the same
    Idempotency-Key and body returns the first result instead of a second import."""
    req_hash = _request_hash(store_id, payload)
    if idempotency_key:
        existing = db.execute(
            select(Job).where(Job.workspace_id == ctx.workspace_id, Job.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if existing is not None:
            prior = existing.payload or {}
            if existing.type == "import.create" and prior.get("request_hash") == req_hash:
                imp = db.get(Import, UUID(prior["import_id"]))
                if imp is not None:
                    return ImportOut.model_validate(imp), True
            raise AppError(
                status_code=409,
                code="idempotency_conflict",
                message="This Idempotency-Key was already used for a different request.",
            )

    imp = Import(
        workspace_id=ctx.workspace_id,
        store_id=store_id,
        storage_key=f"{ctx.workspace_id}/{store_id}",
        sha256="pending",
        status="awaiting_upload",
        mapping={**payload.mapping, "mode": payload.mode, "expected_files": [f.kind for f in payload.files]},
        counts={},
        data_version=0,
    )
    db.add(imp)
    db.flush()
    imp.storage_key = f"{ctx.workspace_id}/{store_id}/{imp.id}"
    if idempotency_key:
        # Record of the key only; no work is queued for import creation.
        db.add(
            Job(
                workspace_id=ctx.workspace_id,
                store_id=store_id,
                type="import.create",
                status="succeeded",
                progress=100,
                idempotency_key=idempotency_key,
                payload={"import_id": str(imp.id), "request_hash": req_hash},
            )
        )
    db.commit()
    db.refresh(imp)
    return ImportOut.model_validate(imp), False


# --- files ---------------------------------------------------------------------------------


def ensure_files_editable(imp: Import, kind: str) -> None:
    if kind not in ALLOWED_KINDS:
        raise AppError(status_code=400, code="invalid_file_kind", message=f"Unsupported kind: {kind}")
    if imp.status not in REVALIDATABLE:
        raise AppError(
            status_code=409,
            code="invalid_import_state",
            message=f"Files cannot change while the import is '{imp.status}'.",
        )


def record_upload(
    db: Session, imp: Import, kind: str, filename: str | None, path: Path, sha256: str, size: int
) -> ImportOut:
    persist_upload(db, imp.workspace_id, imp.store_id, imp.id, kind, path)
    counts = dict(imp.counts or {})
    uploaded = dict(counts.get("uploaded_files", {}))
    uploaded[kind] = {"filename": filename, "bytes": size, "sha256": sha256}
    counts["uploaded_files"] = uploaded
    imp.counts = counts
    imp.sha256 = hashlib.sha256(json.dumps(uploaded, sort_keys=True).encode()).hexdigest()
    # New file content invalidates any earlier validation result.
    imp.status = "awaiting_upload"
    db.commit()
    db.refresh(imp)
    return ImportOut.model_validate(imp)


def _parts_prefix(imp: Import, kind: str) -> str:
    return f"{filestore.import_prefix(imp.workspace_id, imp.store_id, imp.id)}parts/{kind}/"


def store_part(db: Session, imp: Import, kind: str, index: int, body: bytes, max_file_bytes: int) -> None:
    """Save one part (replacing an earlier copy of it) if the whole file stays under the limit."""
    prefix = _parts_prefix(imp, kind)
    key = f"{prefix}{index:04d}"
    others = sum(size for k, size in filestore.sizes(db, prefix).items() if k != key)
    if others + len(body) > max_file_bytes:
        raise AppError(status_code=413, code="file_too_large", message="File exceeds the 50 MB limit.")
    filestore.put_bytes(db, key, imp.workspace_id, body)
    db.commit()


def check_parts(db: Session, imp: Import, kind: str, parts: int) -> None:
    prefix = _parts_prefix(imp, kind)
    stored = set(filestore.sizes(db, prefix))
    expected = {f"{prefix}{i:04d}" for i in range(parts)}
    if stored != expected:
        missing = sorted(int(k[len(prefix):]) for k in expected - stored)
        raise AppError(
            status_code=400,
            code="parts_mismatch",
            message=(f"Missing parts: {missing[:10]}." if missing
                     else "More parts were uploaded than declared; upload the file again."),
        )


def iter_parts(db: Session, imp: Import, kind: str, parts: int) -> Iterator[bytes]:
    prefix = _parts_prefix(imp, kind)
    for i in range(parts):
        yield filestore.read(db, f"{prefix}{i:04d}") or b""


def drop_parts(db: Session, imp: Import, kind: str) -> None:
    """Delete the parts once assembled (committed: a later failure must not bring them back)."""
    filestore.delete_prefix(db, _parts_prefix(imp, kind))
    db.commit()


# --- validate and commit -------------------------------------------------------------------


def request_validation(db: Session, imp: Import, user_id: str, settings: Settings) -> dict[str, Any]:
    active = find_active_job(db, imp.store_id, "import.validate", import_id=str(imp.id))
    if active is not None:
        return job_response(imp, active)
    if imp.status not in REVALIDATABLE:
        raise AppError(
            status_code=409,
            code="invalid_import_state",
            message=f"Import cannot be validated while '{imp.status}'.",
        )
    if not (imp.counts or {}).get("uploaded_files"):
        raise AppError(status_code=400, code="no_files_uploaded", message="No CSV files uploaded for this import.")
    imp.status = "validating"
    return _queue(db, imp, "import.validate", user_id, settings)


def request_commit(db: Session, imp: Import, user_id: str, settings: Settings) -> tuple[dict[str, Any], bool]:
    """Queue the commit. Returns (response, already_committed)."""
    if imp.status == "succeeded":
        return job_response(imp, None), True
    active = find_active_job(db, imp.store_id, "import.commit", import_id=str(imp.id))
    if active is not None:
        return job_response(imp, active), False
    if imp.status != "awaiting_confirmation":
        raise AppError(
            status_code=422,
            code="invalid_import_state",
            message=f"Import must be in 'awaiting_confirmation' state (current: '{imp.status}').",
        )
    imp.status = "queued"
    return _queue(db, imp, "import.commit", user_id, settings), False


def _queue(db: Session, imp: Import, job_type: str, user_id: str, settings: Settings) -> dict[str, Any]:
    job = create_job(
        db,
        workspace_id=imp.workspace_id,
        store_id=imp.store_id,
        job_type=job_type,
        payload={"import_id": str(imp.id), "requested_by": user_id},
    )
    db.commit()
    dispatch(db, job, settings)
    db.refresh(imp)
    db.refresh(job)
    return job_response(imp, job)


# --- demo ----------------------------------------------------------------------------------


def demo_fixture_dir(settings: Settings) -> Path:
    # Resolved per call, not at import, so a missing fixture can never stop the API starting.
    candidate = Path(settings.demo_fixture_dir) if settings.demo_fixture_dir else DEMO_FIXTURE_DIR
    if candidate.is_dir():
        return candidate
    raise AppError(status_code=503, code="demo_unavailable", message="Demo dataset is not installed.")


def load_demo(db: Session, ctx: TenantContext, store: Store, settings: Settings) -> ImportOut:
    """Load the verified mini_store fixture synchronously (it is tiny) for onboarding."""
    fixture_dir = demo_fixture_dir(settings)
    files: dict[str, bytes] = {}
    for kind in ("orders", "order_items", "products", "refunds"):
        path = fixture_dir / f"{kind}.csv"
        if path.exists():
            files[kind] = path.read_bytes()

    staged = validate_import_files(files, store_currency=store.currency, mapping={"mode": "upsert"})
    if staged.errors:
        raise AppError(
            status_code=422,
            code="demo_currency_mismatch",
            message="Demo fixture uses INR; create an INR store to load the demo dataset.",
            details=[e.to_dict() for e in staged.errors[:5]],
        )

    imp = Import(
        workspace_id=ctx.workspace_id,
        store_id=store.id,
        storage_key=f"{ctx.workspace_id}/{store.id}/demo",
        sha256="demo-mini-store",
        status="awaiting_confirmation",
        mapping={"mode": "upsert", "source": "mini_store_demo"},
        counts={},
        data_version=0,
    )
    db.add(imp)
    db.flush()
    for kind, content in files.items():
        path, _ = save_quarantine_file(ctx.workspace_id, store.id, imp.id, kind, content)
        persist_upload(db, ctx.workspace_id, store.id, imp.id, kind, path)

    imp = commit_staged_import(db, imp, store, staged)
    refresh = create_job(
        db,
        workspace_id=ctx.workspace_id,
        store_id=store.id,
        job_type="store.refresh",
        payload={"reason": "demo_import", "import_id": str(imp.id)},
    )
    db.commit()
    dispatch_followup(db, refresh, settings)
    db.refresh(imp)
    return ImportOut.model_validate(imp)


# --- delete --------------------------------------------------------------------------------


def delete_import(db: Session, imp: Import, store: Store, actor_id: str) -> dict[str, Any]:
    """Remove an import: roll its rows back, rebuild aggregates, drop stale predictions."""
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
        db.execute(delete(Anomaly).where(Anomaly.store_id == store.id, Anomaly.status == "open"))
    else:
        # Never committed: nothing to roll back.
        imp.status = "canceled"

    audit.record(db, store.workspace_id, actor_id, "import.deleted", "import", imp.id,
                 {"new_data_version": store.data_version, **rollback_counts})
    filestore.delete_prefix(db, filestore.import_prefix(imp.workspace_id, imp.store_id, imp.id))
    db.commit()

    # Raw upload files are no longer needed once the import is removed.
    shutil.rmtree(get_import_dir(imp.workspace_id, imp.store_id, imp.id, create=False), ignore_errors=True)
    return {"status": "deleted", "import_id": str(imp.id), "data_version": store.data_version, **rollback_counts}
