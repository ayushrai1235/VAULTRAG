from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.services.audit import AuditService


@pytest.mark.asyncio
async def test_audit_service_redacts_sensitive_text_keys() -> None:
    db = AsyncMock()
    db.execute = AsyncMock(return_value=MagicMock())
    db.add = MagicMock()
    db.flush = AsyncMock()

    svc = AuditService()
    entry = await svc.log(
        db,
        tenant_id=uuid4(),
        actor_user_id=uuid4(),
        action="authz_denied",
        resource_type="document",
        resource_ids=["doc-1"],
        outcome="deny",
        metadata={
            "latency_ms": 12,
            "raw_text": "SECRET SALARY DATA",
            "chunk_text": "MUST NOT BE LOGGED",
            "excerpt": "CONFIDENTIAL",
        },
    )
    assert entry.outcome == "deny"
    assert entry.metadata_json == {"latency_ms": 12}
    db.add.assert_called_once_with(entry)
    db.flush.assert_awaited_once()
