import hashlib
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Header, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.supabase import AuthenticatedUser, get_current_user
from app.auth.tenant import verify_store_access
from app.core.errors import AppError
from app.db.session import get_db
from app.models import AuditEvent, Import, Job, Store
from app.schemas.imports import ImportCreate, ImportOut
from app.services.ingestion.committer import commit_staged_import
from app.services.ingestion.storage import ALLOWED_KINDS, get_import_dir, save_quarantine_file
from app.services.ingestion.validator import validate_import_files

router = APIRouter(tags=["imports"])

DEMO_FIXTURE_DIR = Path(__file__).resolve().parents[4] / "data" / "fixtures" / "mini_store"


def _get_import_for_user(db: Session, user_id: str, import_id: UUID, min_role: str = "viewer") -> tuple[Import, Store]:
    imp = db.get(Import, import_id)
    if imp is None:
        raise AppError(status_code=404, code="resource_not_found", message="Import not found.")
    verify_store_access(db, user_id, imp.store_id, min_role=min_role)
    store = db.get(Store, imp.store_id)
    assert store is not None
    return imp, store


def _load_staged_bytes(imp: Import) -> dict[str, bytes]:
    import_dir = get_import_dir(imp.workspace_id, imp.store_id, imp.id)
    files: dict[str, bytes] = {}
    for kind in ALLOWED_KINDS:
        path = import_dir / f"{kind}.csv"
        if path.exists():
            files[kind] = path.read_bytes()
    return files


@router.post("/stores/{store_id}/imports", response_model=ImportOut, status_code=status.HTTP_201_CREATED)
def create_import(
    store_id: UUID,
    payload: ImportCreate,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ImportOut:
    ctx = verify_store_access(db, user.user_id, store_id, min_role="editor")

    if idempotency_key:
        existing_job = db.execute(
            select(Job).where(
                Job.workspace_id == ctx.workspace_id,
                Job.idempotency_key == idempotency_key,
            )
        ).scalar_one_or_none()
        if existing_job is not None:
            raise AppError(
                status_code=409,
                code="idempotency_conflict",
                message="An import job with this Idempotency-Key already exists.",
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

    if idempotency_key:
        db.add(
            Job(
                workspace_id=ctx.workspace_id,
                store_id=store_id,
                type="import",
                status="awaiting_upload",
                progress=0,
                idempotency_key=idempotency_key,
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
    content = await file.read()
    _, sha256 = save_quarantine_file(imp.workspace_id, imp.store_id, imp.id, kind, content)

    counts = dict(imp.counts or {})
    uploaded = dict(counts.get("uploaded_files", {}))
    uploaded[kind] = {"filename": file.filename, "bytes": len(content), "sha256": sha256}
    counts["uploaded_files"] = uploaded
    imp.counts = counts
    imp.sha256 = hashlib.sha256(str(sorted(uploaded.items())).encode()).hexdigest()
    db.commit()
    db.refresh(imp)
    return ImportOut.model_validate(imp)


@router.post("/imports/{import_id}/validate", response_model=ImportOut)
def validate_import(
    import_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ImportOut:
    imp, store = _get_import_for_user(db, user.user_id, import_id, min_role="editor")
    files = _load_staged_bytes(imp)
    if not files:
        raise AppError(status_code=400, code="no_files_uploaded", message="No CSV files uploaded for this import.")

    staged = validate_import_files(files, store_currency=store.currency, mapping=imp.mapping)
    has_errors = len(staged.errors) > 0
    imp.status = "failed" if has_errors else "awaiting_confirmation"
    imp.counts = {
        **(imp.counts or {}),
        **staged.counts,
        "validation_errors": [e.to_dict() for e in staged.errors[:100]],
    }
    db.commit()
    db.refresh(imp)
    return ImportOut.model_validate(imp)


@router.post("/imports/{import_id}/confirm", response_model=ImportOut)
def confirm_import(
    import_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ImportOut:
    imp, store = _get_import_for_user(db, user.user_id, import_id, min_role="editor")
    if imp.status == "succeeded":
        return ImportOut.model_validate(imp)
    if imp.status != "awaiting_confirmation":
        raise AppError(
            status_code=422,
            code="invalid_import_state",
            message=f"Import must be in 'awaiting_confirmation' state (current: '{imp.status}').",
        )

    files = _load_staged_bytes(imp)
    staged = validate_import_files(files, store_currency=store.currency, mapping=imp.mapping)
    if staged.errors:
        imp.status = "failed"
        db.commit()
        raise AppError(status_code=422, code="validation_failed", message="Validation errors prevent commit.")

    imp = commit_staged_import(db, imp, store, staged)
    db.add(
        AuditEvent(
            workspace_id=store.workspace_id,
            actor_id=user.user_id,
            action="import.confirmed",
            target_type="import",
            target_id=str(imp.id),
            metadata_json={"data_version": imp.data_version, "counts": imp.counts},
        )
    )
    db.commit()
    db.refresh(imp)
    return ImportOut.model_validate(imp)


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
            select(Import).where(Import.store_id == store_id).order_by(Import.created_at.desc())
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
) -> ImportOut:
    """Load the verified mini_store fixture into the store for quick onboarding."""
    ctx = verify_store_access(db, user.user_id, store_id, min_role="editor")
    store = db.get(Store, store_id)
    assert store is not None

    files: dict[str, bytes] = {}
    for kind in ("orders", "order_items", "products", "refunds"):
        path = DEMO_FIXTURE_DIR / f"{kind}.csv"
        if path.exists():
            files[kind] = path.read_bytes()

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
        save_quarantine_file(ctx.workspace_id, store_id, imp.id, kind, content)

    staged = validate_import_files(files, store_currency=store.currency, mapping=imp.mapping)
    if staged.errors:
        raise AppError(
            status_code=422,
            code="demo_currency_mismatch",
            message="Demo fixture uses INR; create an INR store to load the demo dataset.",
            details=[e.to_dict() for e in staged.errors[:5]],
        )

    imp = commit_staged_import(db, imp, store, staged)
    return ImportOut.model_validate(imp)
