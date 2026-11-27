from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import set_tenant_context
from app.models.audit import AuditLog

_REDACTED_KEYS = frozenset({"raw_text", "chunk_text", "contextualized_text", "excerpt"})


class AuditService:
    """Immutable audit log writer (strictly redacts confidential document text)."""

    async def log(
        self,
        db: AsyncSession,
        *,
        tenant_id: UUID,
        actor_user_id: UUID,
        action: str,
        resource_type: str,
        resource_ids: list[str],
        outcome: str,
        trace_id: UUID | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> AuditLog:
        """Insert a non-PII, non-confidential audit event into `audit_logs`."""
        await set_tenant_context(db, str(tenant_id))

        safe_metadata = None
        if metadata is not None:
            safe_metadata = {
                k: v for k, v in metadata.items() if k.lower() not in _REDACTED_KEYS
            }

        entry = AuditLog(
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action=action,
            resource_type=resource_type,
            resource_ids=resource_ids,
            outcome=outcome,
            trace_id=trace_id,
            metadata_json=safe_metadata,
        )
        db.add(entry)
        await db.flush()
        return entry
