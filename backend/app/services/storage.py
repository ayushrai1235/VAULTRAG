import re
import shutil
from pathlib import Path
from uuid import UUID

from app.core.config import get_settings

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _storage_root() -> Path:
    root = Path(get_settings().STORAGE_DIR).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def sanitize_filename(filename: str) -> str:
    """Reduce an untrusted upload filename to a flat, traversal-safe basename."""
    normalized = (filename or "").replace("\\", "/")
    base = Path(normalized).name
    cleaned = _SAFE_FILENAME_RE.sub("_", base).strip(".")
    if not cleaned or cleaned in {".", ".."}:
        return "document"
    return cleaned[:128]


def _ensure_within_root(path: Path, root: Path) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(root) or resolved == root:
        raise ValueError("Invalid storage path outside storage root")
    return resolved


def save_document_bytes(
    tenant_id: UUID, doc_id: UUID, version: int, filename: str, data: bytes
) -> str:
    """Persist uploaded document bytes under tenant/doc/version directory."""
    root = _storage_root()
    safe_name = sanitize_filename(filename)
    target_dir = root / str(tenant_id) / str(doc_id) / f"v{version}"
    resolved_dir = _ensure_within_root(target_dir, root)
    resolved_dir.mkdir(parents=True, exist_ok=True)
    target_path = _ensure_within_root(resolved_dir / safe_name, root)
    target_path.write_bytes(data)
    return str(target_path)


def read_document_bytes(storage_path: str) -> bytes:
    """Read raw document bytes from local storage after enforcing root containment."""
    root = _storage_root()
    path = _ensure_within_root(Path(storage_path), root)
    return path.read_bytes()


def delete_document_dir(tenant_id: UUID, doc_id: UUID) -> None:
    """Remove all stored file versions for a document inside storage root."""
    root = _storage_root()
    doc_dir = _ensure_within_root(root / str(tenant_id) / str(doc_id), root)
    if doc_dir.exists():
        shutil.rmtree(doc_dir, ignore_errors=True)
