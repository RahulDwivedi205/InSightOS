import hashlib
from pathlib import Path
from uuid import UUID

from app.core.config import get_settings

ALLOWED_KINDS = {"orders", "order_items", "products", "refunds"}


def get_import_dir(workspace_id: UUID, store_id: UUID, import_id: UUID) -> Path:
    root = Path(get_settings().storage_local_root).resolve()
    target = (root / str(workspace_id) / str(store_id) / str(import_id)).resolve()
    if root not in target.parents:
        raise ValueError("Invalid storage path.")
    target.mkdir(parents=True, exist_ok=True)
    return target


def save_quarantine_file(
    workspace_id: UUID,
    store_id: UUID,
    import_id: UUID,
    kind: str,
    content: bytes,
) -> tuple[Path, str]:
    if kind not in ALLOWED_KINDS:
        raise ValueError(f"Unsupported file kind: {kind}")
    import_dir = get_import_dir(workspace_id, store_id, import_id)
    file_path = import_dir / f"{kind}.csv"
    file_path.write_bytes(content)
    sha256 = hashlib.sha256(content).hexdigest()
    return file_path, sha256
