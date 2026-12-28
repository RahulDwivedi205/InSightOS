import hashlib
import json
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Header, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import AuthenticatedUser, get_current_user
from app.auth.tenant import verify_store_access
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.db.session import get_db
from app.jobs.service import (
    create_job,
    dispatch,
    dispatch_followup,
    find_active_job,
    recover_import_state,
    serialize_job,
)
from app.models import Import, Job, Store
from app.schemas.imports import ImportCreate, ImportOut
from app.services.ingestion.committer import commit_staged_import
from app.services.ingestion.storage import (
    ALLOWED_KINDS,
    UploadRejected,
    check_filename,
    persist_upload,
    save_quarantine_file,
    save_quarantine_stream,
)
from app.services.ingestion.validator import validate_import_files

router = APIRouter(tags=["imports"])



def _demo_fixture_dir(settings: Settings) -> Path:
    if settings.demo_fixture_dir:
        return Path(settings.demo_fixture_dir)
    # Source checkout: walk up to the repository's data/ directory. Resolved per call, not
    # at import, so a missing fixture can never stop the API from starting.
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "data" / "fixtures" / "mini_store"
        if candidate.is_dir():
            return candidate
    raise AppError(status_code=503, code="demo_unavailable", message="Demo dataset is not installed.")
_UPLOAD_CHUNK = 1024 * 1024
# States in which the staged files may still change and be (re)validated.
_REVALIDATABLE = {"awaiting_upload", "awaiting_confirmation", "failed"}


def _get_import_for_user(
    db: Session, user_id: str, import_id: UUID, min_role: str = "viewer"
) -> tuple[Import, Store]:
    imp = db.get(Import, import_id)
    if imp is None:
        raise AppError(status_code=404, code="resource_not_found", message="Import not found.")
    verify_store_access(db, user_id, imp.store_id, min_role=min_role)
    store = db.get(Store, imp.store_id)
    assert store is not None
    if min_role != "viewer":  # about to act on it: never block on a job that will not finish
        recover_import_state(db, imp)
    return imp, store


def _import_job_response(imp: Import, job: Job | None) -> dict[str, Any]:
    return {
        "import": ImportOut.model_validate(imp).model_dump(mode="json"),
        "job": serialize_job(job) if job is not None else None,
    }


def _request_hash(store_id: UUID, payload: ImportCreate) -> str:
    body = json.dumps(
        {"store_id": str(store_id), **payload.model_dump(mode="json")}, sort_keys=True
    )
    return hashlib.sha256(body.encode()).hexdigest()


@router.post("/stores/{store_id}/imports", response_model=ImportOut, status_code=status.HTTP_201_CREATED)
def create_import(
    store_id: UUID,
    payload: ImportCreate,
    response: Response,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=128)] = None,
) -> ImportOut:
    ctx = verify_store_access(db, user.user_id, store_id, min_role="editor")
    req_hash = _request_hash(store_id, payload)

    if idempotency_key:
        existing = db.execute(
            select(Job).where(
                Job.workspace_id == ctx.workspace_id, Job.idempotency_key == idempotency_key
            )
        ).scalar_one_or_none()
        if existing is not None:
            prior = (existing.payload or {})
            if existing.type == "import.create" and prior.get("request_hash") == req_hash:
                imp = db.get(Import, UUID(prior["import_id"]))
                if imp is not None:
                    response.status_code = status.HTTP_200_OK  # safe retry: same result
                    return ImportOut.model_validate(imp)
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
    return ImportOut.model_validate(imp)


@router.post("/imports/{import_id}/files/{kind}", response_model=ImportOut)
async def upload_import_file(
    import_id: UUID,
    kind: str,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File()],
) -> ImportOut:
    if kind not in ALLOWED_KINDS:
        raise AppError(status_code=400, code="invalid_file_kind", message=f"Unsupported kind: {kind}")

    imp, _ = _get_import_for_user(db, user.user_id, import_id, min_role="editor")
    if imp.status not in _REVALIDATABLE:
        raise AppError(
            status_code=409,
            code="invalid_import_state",
            message=f"Files cannot change while the import is '{imp.status}'.",
        )

    async def chunks():
        while chunk := await file.read(_UPLOAD_CHUNK):
            yield chunk

    try:
        check_filename(file.filename)
        path, sha256, size = await save_quarantine_stream(
            imp.workspace_id, imp.store_id, imp.id, kind, chunks()
        )
    except UploadRejected as exc:
        raise AppError(status_code=exc.status_code, code=exc.code, message=exc.message) from exc
    persist_upload(db, imp.workspace_id, imp.store_id, imp.id, kind, path)

    counts = dict(imp.counts or {})
    uploaded = dict(counts.get("uploaded_files", {}))
    uploaded[kind] = {"filename": file.filename, "bytes": size, "sha256": sha256}
    counts["uploaded_files"] = uploaded
    imp.counts = counts
    imp.sha256 = hashlib.sha256(json.dumps(uploaded, sort_keys=True).encode()).hexdigest()
    # New file content invalidates any earlier validation result.
    imp.status = "awaiting_upload"
    db.commit()
    db.refresh(imp)
    return ImportOut.model_validate(imp)


@router.post("/imports/{import_id}/validate", status_code=status.HTTP_202_ACCEPTED)
def validate_import(
    import_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    imp, _ = _get_import_for_user(db, user.user_id, import_id, min_role="editor")
    active = find_active_job(db, imp.store_id, "import.validate", import_id=str(imp.id))
    if active is not None:
        return _import_job_response(imp, active)
    if imp.status not in _REVALIDATABLE:
        raise AppError(
            status_code=409,
            code="invalid_import_state",
            message=f"Import cannot be validated while '{imp.status}'.",
        )
    if not (imp.counts or {}).get("uploaded_files"):
        raise AppError(status_code=400, code="no_files_uploaded", message="No CSV files uploaded for this import.")

    imp.status = "validating"
    job = create_job(
        db,
        workspace_id=imp.workspace_id,
        store_id=imp.store_id,
        job_type="import.validate",
        payload={"import_id": str(imp.id), "requested_by": user.user_id},
    )
    db.commit()
    dispatch(db, job, settings)
    db.refresh(imp)
    db.refresh(job)
    return _import_job_response(imp, job)


@router.post("/imports/{import_id}/confirm", status_code=status.HTTP_202_ACCEPTED)
def confirm_import(
    import_id: UUID,
    response: Response,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    imp, _ = _get_import_for_user(db, user.user_id, import_id, min_role="editor")
    if imp.status == "succeeded":
        response.status_code = status.HTTP_200_OK  # idempotent: already committed
        return _import_job_response(imp, None)
    active = find_active_job(db, imp.store_id, "import.commit", import_id=str(imp.id))
    if active is not None:
        return _import_job_response(imp, active)
    if imp.status != "awaiting_confirmation":
        raise AppError(
            status_code=422,
            code="invalid_import_state",
            message=f"Import must be in 'awaiting_confirmation' state (current: '{imp.status}').",
        )

    imp.status = "queued"
    job = create_job(
        db,
        workspace_id=imp.workspace_id,
        store_id=imp.store_id,
        job_type="import.commit",
        payload={"import_id": str(imp.id), "requested_by": user.user_id},
    )
    db.commit()
    dispatch(db, job, settings)
    db.refresh(imp)
    db.refresh(job)
    return _import_job_response(imp, job)


@router.get("/imports/{import_id}", response_model=ImportOut)
def get_import(
    import_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ImportOut:
    imp, _ = _get_import_for_user(db, user.user_id, import_id, min_role="viewer")
    return ImportOut.model_validate(imp)


@router.get("/stores/{store_id}/imports", response_model=list[ImportOut])
def list_imports(
    store_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[ImportOut]:
    verify_store_access(db, user.user_id, store_id, min_role="viewer")
    rows = (
        db.execute(
            select(Import)
            .where(Import.store_id == store_id, Import.status != "canceled")
            .order_by(Import.created_at.desc())
            .limit(100)
        )
        .scalars()
        .all()
    )
    return [ImportOut.model_validate(r) for r in rows]


@router.post("/stores/{store_id}/demo-import", response_model=ImportOut, status_code=status.HTTP_201_CREATED)
def run_demo_import(
    store_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ImportOut:
    """Load the verified mini_store fixture synchronously (it is tiny) for onboarding."""
    ctx = verify_store_access(db, user.user_id, store_id, min_role="editor")
    store = db.get(Store, store_id)
    assert store is not None

    fixture_dir = _demo_fixture_dir(settings)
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
        store_id=store_id,
        storage_key=f"{ctx.workspace_id}/{store_id}/demo",
        sha256="demo-mini-store",
        status="awaiting_confirmation",
        mapping={"mode": "upsert", "source": "mini_store_demo"},
        counts={},
        data_version=0,
    )
    db.add(imp)
    db.flush()
    for kind, content in files.items():
        path, _ = save_quarantine_file(ctx.workspace_id, store_id, imp.id, kind, content)
        persist_upload(db, ctx.workspace_id, store_id, imp.id, kind, path)

    imp = commit_staged_import(db, imp, store, staged)
    refresh = create_job(
        db,
        workspace_id=ctx.workspace_id,
        store_id=store_id,
        job_type="store.refresh",
        payload={"reason": "demo_import", "import_id": str(imp.id)},
    )
    db.commit()
    dispatch_followup(db, refresh, settings)
    db.refresh(imp)
    return ImportOut.model_validate(imp)
