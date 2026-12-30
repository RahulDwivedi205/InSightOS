"""Imports: HTTP handling (streamed uploads, parts, status codes) and access checks. The
workflow itself lives in app.services.ingestion.imports."""

from collections.abc import AsyncIterator, Iterable
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Header, Request, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.deps import AuthenticatedUser, get_current_user
from app.auth.tenant import verify_store_access
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.pagination import Page, PageParams, page_params
from app.db.session import get_db
from app.models import Import
from app.schemas.imports import ImportCreate, ImportOut
from app.services.ingestion import imports
from app.services.ingestion.storage import UploadRejected, check_filename, save_quarantine_stream
from app.services.ingestion.validator import MAX_FILE_BYTES
from app.services.workspaces import get_store

router = APIRouter(tags=["imports"])

CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
Db = Annotated[Session, Depends(get_db)]
LiveSettings = Annotated[Settings, Depends(get_settings)]

_UPLOAD_CHUNK = 1024 * 1024
# Vercel rejects request bodies over 4.5 MB, so the web app sends files in parts of at most
# this size and then asks for them to be assembled (PUT .../parts/{index}, POST .../complete).
PART_MAX_BYTES = 4 * 1024 * 1024
MAX_PARTS = 64


def _import_for(db: Session, user_id: str, import_id: UUID, min_role: str) -> Import:
    imp = imports.get_import(db, import_id)
    verify_store_access(db, user_id, imp.store_id, min_role=min_role)
    if min_role != "viewer":
        imports.prepare_for_action(db, imp)
    return imp


def _editable(db: Session, user_id: str, import_id: UUID, kind: str) -> Import:
    imp = _import_for(db, user_id, import_id, "editor")
    imports.ensure_files_editable(imp, kind)
    return imp


async def _save_upload(imp: Import, kind: str, filename: str | None, chunks: AsyncIterator[bytes]) -> tuple:
    try:
        check_filename(filename)
        return await save_quarantine_stream(imp.workspace_id, imp.store_id, imp.id, kind, chunks)
    except UploadRejected as exc:
        raise AppError(status_code=exc.status_code, code=exc.code, message=exc.message) from exc


def _too_large(message: str) -> AppError:
    return AppError(status_code=413, code="file_too_large", message=message)


@router.post("/stores/{store_id}/imports", response_model=ImportOut, status_code=status.HTTP_201_CREATED)
def create_import(
    store_id: UUID,
    payload: ImportCreate,
    response: Response,
    user: CurrentUser,
    db: Db,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=128)] = None,
) -> ImportOut:
    ctx = verify_store_access(db, user.user_id, store_id, min_role="editor")
    imp, replayed = imports.create_import(db, ctx, store_id, payload, idempotency_key)
    if replayed:
        response.status_code = status.HTTP_200_OK  # safe retry: same result
    return imp


@router.post("/imports/{import_id}/files/{kind}", response_model=ImportOut)
async def upload_import_file(
    import_id: UUID, kind: str, user: CurrentUser, db: Db, file: Annotated[UploadFile, File()]
) -> ImportOut:
    imp = _editable(db, user.user_id, import_id, kind)

    async def chunks():
        while chunk := await file.read(_UPLOAD_CHUNK):
            yield chunk

    path, sha256, size = await _save_upload(imp, kind, file.filename, chunks())
    return imports.record_upload(db, imp, kind, file.filename, path, sha256, size)


@router.put("/imports/{import_id}/files/{kind}/parts/{index}")
async def upload_import_file_part(
    import_id: UUID, kind: str, index: int, request: Request, user: CurrentUser, db: Db
) -> dict[str, Any]:
    """One part of a file, as the raw request body. Parts live in Postgres so any API instance
    can assemble them; resending a part replaces it."""
    imp = _editable(db, user.user_id, import_id, kind)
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
    imports.store_part(db, imp, kind, index, bytes(body), MAX_FILE_BYTES)
    return {"import_id": str(imp.id), "kind": kind, "index": index, "bytes": len(body)}


class PartsComplete(BaseModel):
    filename: str | None = Field(default=None, max_length=255)
    parts: int = Field(ge=1, le=MAX_PARTS)
    # SHA-256 of the whole file as the browser read it; checked after assembly when given.
    sha256: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")


@router.post("/imports/{import_id}/files/{kind}/complete", response_model=ImportOut)
async def complete_import_file(
    import_id: UUID, kind: str, payload: PartsComplete, user: CurrentUser, db: Db
) -> ImportOut:
    """Assemble parts 0..parts-1 into the file, with the same checks as a single upload."""
    imp = _editable(db, user.user_id, import_id, kind)
    imports.check_parts(db, imp, kind, payload.parts)

    async def chunks(parts: Iterable[bytes]):
        for part in parts:
            yield part

    path, sha256, size = await _save_upload(
        imp, kind, payload.filename, chunks(imports.iter_parts(db, imp, kind, payload.parts))
    )
    imports.drop_parts(db, imp, kind)
    if payload.sha256 and payload.sha256 != sha256:
        Path(path).unlink(missing_ok=True)
        raise AppError(status_code=422, code="checksum_mismatch", message="The file changed in transit. Upload it again.")
    return imports.record_upload(db, imp, kind, payload.filename, path, sha256, size)


@router.post("/imports/{import_id}/validate", status_code=status.HTTP_202_ACCEPTED)
def validate_import(import_id: UUID, user: CurrentUser, db: Db, settings: LiveSettings) -> dict[str, Any]:
    imp = _import_for(db, user.user_id, import_id, "editor")
    return imports.request_validation(db, imp, user.user_id, settings)


@router.post("/imports/{import_id}/confirm", status_code=status.HTTP_202_ACCEPTED)
def confirm_import(
    import_id: UUID, response: Response, user: CurrentUser, db: Db, settings: LiveSettings
) -> dict[str, Any]:
    imp = _import_for(db, user.user_id, import_id, "editor")
    body, already = imports.request_commit(db, imp, user.user_id, settings)
    if already:
        response.status_code = status.HTTP_200_OK  # idempotent: already committed
    return body


@router.get("/imports/{import_id}", response_model=ImportOut)
def get_import(import_id: UUID, user: CurrentUser, db: Db) -> ImportOut:
    return ImportOut.model_validate(_import_for(db, user.user_id, import_id, "viewer"))


@router.delete("/imports/{import_id}")
def delete_import(import_id: UUID, user: CurrentUser, db: Db) -> dict:
    """Remove an import and recompute the store's aggregates (owner only)."""
    imp = imports.get_import(db, import_id)
    verify_store_access(db, user.user_id, imp.store_id, min_role="owner")
    return imports.delete_import(db, imp, get_store(db, imp.store_id), user.user_id)


@router.get("/stores/{store_id}/imports", response_model=Page[ImportOut])
def list_imports(
    store_id: UUID, user: CurrentUser, db: Db, page: Annotated[PageParams, Depends(page_params)]
) -> Page[ImportOut]:
    """The store's imports, newest first: {items, next_cursor}."""
    verify_store_access(db, user.user_id, store_id, min_role="viewer")
    items, cursor = imports.list_imports(db, store_id, page)
    return Page(items=items, next_cursor=cursor)


@router.post("/stores/{store_id}/demo-import", response_model=ImportOut, status_code=status.HTTP_201_CREATED)
def run_demo_import(store_id: UUID, user: CurrentUser, db: Db, settings: LiveSettings) -> ImportOut:
    """Load the verified mini_store fixture synchronously (it is tiny) for onboarding."""
    ctx = verify_store_access(db, user.user_id, store_id, min_role="editor")
    return imports.load_demo(db, ctx, get_store(db, store_id), settings)
