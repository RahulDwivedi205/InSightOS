"""Quarantine storage for uploaded CSVs, under tenant-scoped paths.

Uploads are streamed to disk in chunks with the size limit enforced while reading, so an
oversized or hostile upload never sits in memory. With STORAGE_BACKEND=local the API and worker
share this root (same volume); with STORAGE_BACKEND=database each accepted file is also stored in
Postgres and the worker fetches it from there (see app.services.filestore).
"""

import hashlib
import os
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.services import filestore
from app.services.ingestion.validator import MAX_FILE_BYTES

ALLOWED_KINDS = {"orders", "order_items", "products", "refunds"}
_CHUNK = 1024 * 1024

# Magic numbers of formats that are never valid CSV (archives, Office, PDF, executables).
_REJECTED_SIGNATURES = (
    b"PK\x03\x04",  # zip / xlsx / docx
    b"\x1f\x8b",  # gzip
    b"7z\xbc\xaf",  # 7z
    b"Rar!",  # rar
    b"%PDF",
    b"\xd0\xcf\x11\xe0",  # legacy Office
    b"MZ",  # Windows executable
    b"\x7fELF",
)


class UploadRejected(Exception):
    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def get_import_dir(workspace_id: UUID, store_id: UUID, import_id: UUID, create: bool = True) -> Path:
    root = Path(get_settings().storage_local_root).resolve()
    target = (root / str(workspace_id) / str(store_id) / str(import_id)).resolve()
    if root not in target.parents:
        raise ValueError("Invalid storage path.")
    if create:
        target.mkdir(parents=True, exist_ok=True)
    return target


def persist_upload(
    db: Session, workspace_id: UUID, store_id: UUID, import_id: UUID, kind: str, path: Path
) -> None:
    """Store an accepted upload for other hosts (database storage; no-op locally)."""
    prefix = filestore.import_prefix(workspace_id, store_id, import_id)
    filestore.put(db, f"{prefix}{kind}.csv", workspace_id, path)


def staged_file_paths(
    workspace_id: UUID, store_id: UUID, import_id: UUID, db: Session | None = None
) -> dict[str, Path]:
    if db is not None and filestore.enabled():
        filestore.fetch_prefix(
            db,
            filestore.import_prefix(workspace_id, store_id, import_id),
            get_import_dir(workspace_id, store_id, import_id),
        )
    import_dir = get_import_dir(workspace_id, store_id, import_id, create=False)
    return {
        kind: import_dir / f"{kind}.csv"
        for kind in sorted(ALLOWED_KINDS)
        if (import_dir / f"{kind}.csv").is_file()
    }


def _check_leading_bytes(head: bytes) -> None:
    if any(head.startswith(sig) for sig in _REJECTED_SIGNATURES):
        raise UploadRejected("unsupported_format", "File is an archive or binary format, not a CSV.")
    if b"\x00" in head:
        raise UploadRejected("unsupported_format", "File contains binary data, not UTF-8 CSV text.")


def check_filename(filename: str | None) -> None:
    if filename and not filename.lower().endswith((".csv", ".txt")):
        raise UploadRejected("unsupported_format", "Only .csv files are accepted.")


async def save_quarantine_stream(
    workspace_id: UUID,
    store_id: UUID,
    import_id: UUID,
    kind: str,
    chunks: AsyncIterator[bytes],
) -> tuple[Path, str, int]:
    """Stream an upload to quarantine. Returns (path, sha256, size). Removes partial files."""
    if kind not in ALLOWED_KINDS:
        raise ValueError(f"Unsupported file kind: {kind}")
    import_dir = get_import_dir(workspace_id, store_id, import_id)
    final_path = import_dir / f"{kind}.csv"
    tmp_path = import_dir / f".{kind}.csv.part"
    digest = hashlib.sha256()
    size = 0
    try:
        with tmp_path.open("wb") as out:
            first = True
            async for chunk in chunks:
                if first:
                    _check_leading_bytes(chunk[:8192])
                    first = False
                size += len(chunk)
                if size > MAX_FILE_BYTES:
                    raise UploadRejected(
                        "file_too_large", "File exceeds the 50 MB limit.", status_code=413
                    )
                digest.update(chunk)
                out.write(chunk)
        if size == 0:
            raise UploadRejected("empty_file", "Uploaded file is empty.")
        os.replace(tmp_path, final_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return final_path, digest.hexdigest(), size


def save_quarantine_file(
    workspace_id: UUID,
    store_id: UUID,
    import_id: UUID,
    kind: str,
    content: bytes,
) -> tuple[Path, str]:
    """Write trusted in-process content (the bundled demo fixture)."""
    if kind not in ALLOWED_KINDS:
        raise ValueError(f"Unsupported file kind: {kind}")
    file_path = get_import_dir(workspace_id, store_id, import_id) / f"{kind}.csv"
    file_path.write_bytes(content)
    return file_path, hashlib.sha256(content).hexdigest()
