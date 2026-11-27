from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.authorization import AuthorizationService
from app.core.exceptions import ResourceNotFoundError, register_exception_handlers


@pytest.mark.asyncio
async def test_unauthorized_direct_resource_returns_uniform_404() -> None:
    """Direct resource paths must return uniform 404 (not 403) on denial or absence."""
    app = FastAPI()
    register_exception_handlers(app)

    uid = uuid4()
    tid = uuid4()
    other_tenant_doc = uuid4()

    # Simulate authorization check returning False for cross-tenant or unauthorized doc
    authz = AuthorizationService()
    membership = SimpleNamespace(user_id=uid, roles=["public"], is_tenant_admin=False)
    mock_db = AsyncMock()
    res_mem = MagicMock()
    res_mem.scalar_one_or_none.return_value = membership
    res_none = MagicMock()
    res_none.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(side_effect=[MagicMock(), res_mem, res_none])

    @app.get("/api/v1/documents/{doc_id}")
    async def get_doc(doc_id: str, db=Depends(lambda: mock_db)):
        allowed = await authz.check_document_access(db, uid, tid, other_tenant_doc)
        if not allowed:
            raise ResourceNotFoundError()
        return {"id": doc_id}

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get(f"/api/v1/documents/{other_tenant_doc}")

    assert resp.status_code == 404
    assert resp.json() == {"detail": "Resource not found"}
