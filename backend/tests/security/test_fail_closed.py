from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import OperationalError

from app.core.authorization import AuthorizationService
from app.core.database import get_db
from app.core.exceptions import AuthzUnavailableError
from app.main import create_app


@pytest.mark.asyncio
async def test_authz_db_failure_aborts_with_503() -> None:
    app = create_app()
    failing_db = AsyncMock()
    failing_db.execute = AsyncMock(
        side_effect=OperationalError("SELECT 1", {}, Exception("connection refused"))
    )

    async def _override_get_db():
        yield failing_db

    app.dependency_overrides[get_db] = _override_get_db

    # Use auth/refresh with a valid refresh cookie to trigger DB user lookup
    from app.core.security import create_refresh_token

    token = create_refresh_token(user_id=uuid4())
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://testserver", cookies={"refresh_token": token}
    ) as client:
        resp = await client.post("/api/v1/auth/refresh")
    assert resp.status_code == 503
    assert resp.json()["code"] == "AUTHZ_UNAVAILABLE"


@pytest.mark.asyncio
async def test_authorization_service_never_falls_back_on_db_error() -> None:
    failing_db = AsyncMock()
    failing_db.execute = AsyncMock(side_effect=OSError("network unreachable"))
    authz = AuthorizationService()

    with pytest.raises(AuthzUnavailableError) as exc:
        await authz.batch_filter_chunks(
            failing_db, uuid4(), uuid4(), [(uuid4(), uuid4(), 1)]
        )
    assert exc.value.status_code == 503
