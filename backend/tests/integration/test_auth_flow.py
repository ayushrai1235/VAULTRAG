from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.api.v1.auth import reset_login_rate_limiter
from app.core.config import get_settings
from app.core.database import create_engine_and_sessionmaker
from app.core.security import hash_password
from app.main import create_app
from app.models.membership import TenantMembership
from app.models.tenant import Tenant
from app.models.user import User


@pytest.mark.asyncio
async def test_login_and_refresh_flow_against_postgres() -> None:
    """End-to-end login -> refresh token cookie -> authenticated request flow."""
    reset_login_rate_limiter()
    settings = get_settings()
    admin_url = settings.DATABASE_URL_MIGRATIONS
    if not admin_url:
        pytest.fail("DATABASE_URL_MIGRATIONS must be configured for integration tests")

    admin_engine, admin_factory = create_engine_and_sessionmaker(admin_url)
    t_id = uuid4()
    u_id = uuid4()
    email = f"auth-{u_id.hex[:8]}@example.com"
    password = "VaultPassword123!"

    try:
        async with admin_factory() as session, session.begin():
            session.add_all(
                [
                    Tenant(id=t_id, name="Auth Org", slug=f"auth-{t_id.hex[:8]}"),
                    User(id=u_id, email=email, password_hash=hash_password(password)),
                ]
            )
            await session.flush()
            session.add(
                TenantMembership(
                    tenant_id=t_id,
                    user_id=u_id,
                    roles=["hr", "public"],
                    is_tenant_admin=False,
                    status="active",
                )
            )

        app = create_app()
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            login_resp = await client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": password},
            )
            assert login_resp.status_code == 200
            body = login_resp.json()
            assert body["access_token"]
            assert len(body["memberships"]) == 1
            assert body["memberships"][0]["tenant_id"] == str(t_id)
            assert "refresh_token" in login_resp.cookies

            refresh_resp = await client.post("/api/v1/auth/refresh")
            assert refresh_resp.status_code == 200
            assert refresh_resp.json()["access_token"]
    finally:
        async with admin_factory() as session, session.begin():
            await session.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": t_id})
            await session.execute(text("DELETE FROM users WHERE id = :u"), {"u": u_id})
        await admin_engine.dispose()
