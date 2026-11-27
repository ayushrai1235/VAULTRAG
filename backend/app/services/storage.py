import shutil
from pathlib import Path
from uuid import UUID

from app.core.config import get_settings


def _storage_root() -> Path:
    root = Path(get_settings().STORAGE_DIR).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def save_document_bytes(
    tenant_id: UUID, doc_id: UUID, version: int, filename: str, data: bytes
) -> str:
    """Persist uploaded document bytes under tenant/doc/version directory."""
    safe_name = Path(filename).name or "document"
    target_dir = _storage_root() / str(tenant_id) / str(doc_id) / f"v{version}"
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / safe_name
    target_path.write_bytes(data)
    return str(target_path)


def read_document_bytes(storage_path: str) -> bytes:
    """Read raw document bytes from local storage."""
    path = Path(storage_path).resolve()
    root = _storage_root()
    if root not in path.parents and path != root:
        raise ValueError("Invalid storage path outside storage root")
    return path.read_bytes()


def delete_document_dir(tenant_id: UUID, doc_id: UUID) -> None:
    """Remove all stored file versions for a document."""
    doc_dir = _storage_root() / str(tenant_id) / str(doc_id)
    if doc_dir.exists():
        shutil.rmtree(doc_dir, ignore_errors=True)
