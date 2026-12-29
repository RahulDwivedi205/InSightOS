"""Files shared by the API and the worker: uploaded CSVs and model artifacts.

With STORAGE_BACKEND=local (default) the files exist only on disk, so the API and worker must
share one disk (one machine, or one Docker volume). With STORAGE_BACKEND=database every file is
also written to Postgres (`stored_files`, tenant-scoped under RLS) and the disk is a cache that
any host fills on demand. That is what lets the API and worker run as separate services with no
shared disk, as on Render.

Keys are built by InsightOS, never taken from a request:
  imports/<workspace>/<store>/<import>/<kind>.csv
  models/<workspace>/<store>/<run>.ubj
"""

from __future__ import annotations

import hashlib
import os
import uuid
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import StoredFile


def enabled() -> bool:
    return get_settings().storage_backend == "database"


def import_prefix(workspace_id: uuid.UUID, store_id: uuid.UUID, import_id: uuid.UUID) -> str:
    return f"imports/{workspace_id}/{store_id}/{import_id}/"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def put(db: Session, key: str, workspace_id: uuid.UUID, path: Path) -> None:
    """Store the file at `path` under `key`, replacing an earlier version (caller commits)."""
    if not enabled():
        return
    put_bytes(db, key, workspace_id, path.read_bytes())


def put_bytes(db: Session, key: str, workspace_id: uuid.UUID, content: bytes) -> None:
    """Store `content` under `key` in Postgres whatever STORAGE_BACKEND is: for data every API
    process must see, such as the parts of a chunked upload (caller commits)."""
    row = db.get(StoredFile, key)
    if row is None:
        row = StoredFile(key=key, workspace_id=workspace_id)
        db.add(row)
    row.content = content
    row.size_bytes = len(content)
    row.sha256 = hashlib.sha256(content).hexdigest()
    db.flush()


def _write_atomically(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.part")
    tmp.write_bytes(content)
    os.replace(tmp, path)


def fetch(db: Session, key: str, path: Path) -> bool:
    """Make sure `path` holds the stored file `key`; False if the key is not stored."""
    if not enabled():
        return path.is_file()
    stored_sha = db.execute(select(StoredFile.sha256).where(StoredFile.key == key)).scalar_one_or_none()
    if stored_sha is None:
        return False
    if path.is_file() and _sha256(path) == stored_sha:
        return True
    content = db.execute(select(StoredFile.content).where(StoredFile.key == key)).scalar_one()
    _write_atomically(path, content)
    return True


def fetch_prefix(db: Session, prefix: str, directory: Path) -> list[str]:
    """Bring every stored file under `prefix` into `directory` (by file name); returns the names."""
    if not enabled():
        return []
    keys = db.execute(select(StoredFile.key).where(StoredFile.key.startswith(prefix))).scalars().all()
    names = []
    for key in keys:
        name = key[len(prefix):]
        if "/" in name or name.startswith("."):
            continue
        if fetch(db, key, directory / name):
            names.append(name)
    return names


def read(db: Session, key: str) -> bytes | None:
    return db.execute(select(StoredFile.content).where(StoredFile.key == key)).scalar_one_or_none()


def sizes(db: Session, prefix: str) -> dict[str, int]:
    """Key -> size of every stored file under `prefix`."""
    rows = db.execute(select(StoredFile.key, StoredFile.size_bytes).where(StoredFile.key.startswith(prefix)))
    return {key: size for key, size in rows}


def delete_prefix(db: Session, prefix: str) -> None:
    """Remove every stored file under `prefix`, in either storage mode (caller commits)."""
    db.execute(
        delete(StoredFile).where(StoredFile.key.startswith(prefix)),
        execution_options={"synchronize_session": False},
    )
