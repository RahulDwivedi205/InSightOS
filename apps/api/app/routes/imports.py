import hashlib
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Header, Request, Response, UploadFile, status
from pydantic import BaseModel, Field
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
from app.services import filestore
from app.services.ingestion.committer import commit_staged_import
from app.services.ingestion.storage import (
    ALLOWED_KINDS,
    UploadRejected,
    check_filename,
    persist_upload,
    save_quarantine_file,
    save_quarantine_stream,
)
from app.services.ingestion.validator import MAX_FILE_BYTES, validate_import_files

router = APIRouter(tags=["imports"])



DEMO_FIXTURE_DIR = Path(__file__).resolve().parents[1] / "demo_data" / "mini_store"


def _demo_fixture_dir(settings: Settings) -> Path:
    # Resolved per call, not at import, so a missing fixture can never stop the API starting.
    candidate = Path(settings.demo_fixture_dir) if settings.demo_fixture_dir else DEMO_FIXTURE_DIR
    if candidate.is_dir():
        return candidate
    raise AppError(status_code=503, code="demo_unavailable", message="Demo dataset is not installed.")
_UPLOAD_CHUNK = 1024 * 1024
# Vercel rejects request bodies over 4.5 MB, so the web app sends files in parts of at most
# this size and then asks for them to be assembled (PUT .../parts/{index}, POST .../complete).
PART_MAX_BYTES = 4 * 1024 * 1024
MAX_PARTS = 64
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


def _editable_import(db: Session, user_id: str, import_id: UUID, kind: str) -> Import:
    if kind not in ALLOWED_KINDS:
        raise AppError(status_code=400, code="invalid_file_kind", message=f"Unsupported kind: {kind}")
    imp, _ = _get_import_for_user(db, user_id, import_id, min_role="editor")
    if imp.status not in _REVALIDATABLE:
        raise AppError(
            status_code=409,
            code="invalid_import_state",
            message=f"Files cannot change while the import is '{imp.status}'.",
        )
    return imp


async def _save_upload(imp: Import, kind: str, filename: str | None, chunks: AsyncIterator[bytes]) -> tuple:
    try:
        check_filename(filename)
        return await save_quarantine_stream(imp.workspace_id, imp.store_id, imp.id, kind, chunks)
    except UploadRejected as exc:
        raise AppError(status_code=exc.status_code, code=exc.code, message=exc.message) from exc


def _record_upload(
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


@router.post("/imports/{import_id}/files/{kind}", response_model=ImportOut)
async def upload_import_file(
    import_id: UUID,
    kind: str,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File()],
) -> ImportOut:
    imp = _editable_import(db, user.user_id, import_id, kind)

    async def chunks():
        while chunk := await file.read(_UPLOAD_CHUNK):
            yield chunk

    path, sha256, size = await _save_upload(imp, kind, file.filename, chunks())
    return _record_upload(db, imp, kind, file.filename, path, sha256, size)


def _parts_prefix(imp: Import, kind: str) -> str:
    return f"{filestore.import_prefix(imp.workspace_id, imp.store_id, imp.id)}parts/{kind}/"


def _too_large(message: str) -> AppError:
    return AppError(status_code=413, code="file_too_large", message=message)


@router.put("/imports/{import_id}/files/{kind}/parts/{index}")
async def upload_import_file_part(
    import_id: UUID,
    kind: str,
    index: int,
    request: Request,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """One part of a file, as the raw request body. Parts live in Postgres so any API instance
    can assemble them; resending a part replaces it."""
    imp = _editable_import(db, user.user_id, import_id, kind)
    if not 0 <= index < MAX_PARTS:
        raise AppError(status_code=400, code="invalid_part", message=f"Part index must be 0 to {MAX_PARTS - 1}.")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > PART_MAX_BYTES:
        raise _too_large(f"A part can be at most {PART_MAX_BYTES} bytes.")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > PART_MAX_BYTES:
            raise _too_large(f"A part can be at most {PART_MAX_BYTES} bytes.")
    if not body:
        raise AppError(status_code=400, code="empty_part", message="The part is empty.")

    prefix = _parts_prefix(imp, kind)
    key = f"{prefix}{index:04d}"
    others = sum(size for k, size in filestore.sizes(db, prefix).items() if k != key)
    if others + len(body) > MAX_FILE_BYTES:
        raise _too_large("File exceeds the 50 MB limit.")
    filestore.put_bytes(db, key, imp.workspace_id, bytes(body))
    db.commit()
    return {"import_id": str(imp.id), "kind": kind, "index": index, "bytes": len(body)}


class PartsComplete(BaseModel):
    filename: str | None = Field(default=None, max_length=255)
    parts: int = Field(ge=1, le=MAX_PARTS)
    # SHA-256 of the whole file as the browser read it; checked after assembly when given.
    sha256: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")


@router.post("/imports/{import_id}/files/{kind}/complete", response_model=ImportOut)
async def complete_import_file(
    import_id: UUID,
    kind: str,
    payload: PartsComplete,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ImportOut:
    """Assemble parts 0..parts-1 into the file, with the same checks as a single upload."""
    imp = _editable_import(db, user.user_id, import_id, kind)
    prefix = _parts_prefix(imp, kind)
    stored = set(filestore.sizes(db, prefix))
    expected = {f"{prefix}{i:04d}" for i in range(payload.parts)}
    if stored != expected:
        missing = sorted(int(k[len(prefix):]) for k in expected - stored)
        raise AppError(
            status_code=400,
            code="parts_mismatch",
            message=(f"Missing parts: {missing[:10]}." if missing
                     else "More parts were uploaded than declared; upload the file again."),
        )

    async def chunks():
        for i in range(payload.parts):
            yield filestore.read(db, f"{prefix}{i:04d}") or b""

    path, sha256, size = await _save_upload(imp, kind, payload.filename, chunks())
    filestore.delete_prefix(db, prefix)
    if payload.sha256 and payload.sha256 != sha256:
        path.unlink(missing_ok=True)
        db.commit()
        raise AppError(status_code=422, code="checksum_mismatch",
                       message="The file changed in transit. Upload it again.")
    return _record_upload(db, imp, kind, payload.filename, path, sha256, size)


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
