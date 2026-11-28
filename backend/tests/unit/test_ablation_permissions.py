from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.database import get_db
from app.main import create_app
from app.schemas.auth import AuthenticatedUser


@pytest.mark.asyncio
async def test_pipeline_mode_override_blocked_for_non_admin_and_production(
    env_override,
) -> None:
    uid = uuid4()
    tid = uuid4()
    membership = SimpleNamespace(
        user_id=uid, tenant_id=tid, roles=["public"], is_tenant_admin=False, status="active"
    )
    res_mem = MagicMock()
    res_mem.scalar_one_or_none.return_value = membership

    mock_db = AsyncMock()
    mock_db.execute = AsyncMock(side_effect=[MagicMock(), res_mem])

    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        user_id=uid, email="user@example.com", is_platform_operator=False, active_tenant_id=tid
    )
    app.dependency_overrides[get_db] = lambda: mock_db

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.post(
            "/api/v1/chat/query",
            headers={"Accept": "application/json"},
            json={"query": "test", "pipeline_mode": "E1"},
        )
    assert resp.status_code == 403

    # Admin still blocked in production
    env_override["APP_ENV"] = "production"
    env_override["JWT_SECRET_KEY"] = "prod-test-signing-key-9f8e7d6c5b4a3210"
    get_settings.cache_clear()
    admin_membership = SimpleNamespace(
        user_id=uid, tenant_id=tid, roles=["admin"], is_tenant_admin=True, status="active"
    )
    res_admin = MagicMock()
    res_admin.scalar_one_or_none.return_value = admin_membership
    mock_db.execute = AsyncMock(side_effect=[MagicMock(), res_admin])

    app_prod = create_app()
    app_prod.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        user_id=uid, email="admin@example.com", is_platform_operator=False, active_tenant_id=tid
    )
    app_prod.dependency_overrides[get_db] = lambda: mock_db

    async with AsyncClient(
        transport=ASGITransport(app=app_prod), base_url="http://testserver"
    ) as client:
        resp_prod = await client.post(
            "/api/v1/chat/query",
            headers={"Accept": "application/json"},
            json={"query": "test", "pipeline_mode": "E1"},
        )
    assert resp_prod.status_code == 403
