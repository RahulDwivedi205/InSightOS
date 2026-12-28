"""Model artifacts on disk, tenant-scoped and checksummed (PRD 7.4, 9: private artifacts).

Models are stored in XGBoost's own UBJSON format, never pickle, so loading one cannot execute
code. Every load verifies the SHA-256 recorded when it was saved. Artifacts are never overwritten
or deleted on refit, so a prior model stays available for rollback.
"""

from __future__ import annotations

import hashlib
import os
import uuid
from pathlib import Path

import xgboost as xgb
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.services import filestore


class ArtifactError(RuntimeError):
    pass


def _root() -> Path:
    return Path(get_settings().storage_local_root).resolve() / "models"


def artifact_key(workspace_id: uuid.UUID, store_id: uuid.UUID, run_id: uuid.UUID) -> str:
    return f"models/{workspace_id}/{store_id}/{run_id}.ubj"


def _path(key: str) -> Path:
    root = _root()
    path = (root.parent / key).resolve()
    if root not in path.parents:  # keys are built by us, but never trust a stored path blindly
        raise ArtifactError("Artifact path escapes the model store.")
    return path


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def save_model(
    model: xgb.Booster, key: str, db: Session | None = None, workspace_id: uuid.UUID | None = None
) -> str:
    path = _path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part.ubj")
    model.save_model(tmp)
    os.replace(tmp, path)
    if db is not None and workspace_id is not None:
        filestore.put(db, key, workspace_id, path)  # database storage: other hosts can load it
    return sha256_file(path)


def load_model(key: str, expected_sha256: str, db: Session | None = None) -> xgb.Booster:
    path = _path(key)
    if db is not None:
        filestore.fetch(db, key, path)
    if not path.is_file():
        raise ArtifactError(f"Model artifact {key} is missing.")
    if sha256_file(path) != expected_sha256:
        raise ArtifactError(f"Model artifact {key} failed its checksum; refusing to load it.")
    model = xgb.Booster()
    model.load_model(path)
    return model
