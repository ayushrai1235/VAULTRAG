import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.main import create_app


@pytest.mark.asyncio
async def test_demo_switch_disabled_in_production(env_override) -> None:
    env_override["APP_ENV"] = "production"
    env_override["JWT_SECRET_KEY"] = "prod-test-signing-key-9f8e7d6c5b4a3210"
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.post(
            "/api/v1/auth/demo-switch",
            json={"demo_persona_id": "acme_admin"},
        )
        cfg = await client.get("/api/v1/auth/config")
    assert resp.status_code == 404
    assert cfg.status_code == 200
    assert cfg.json() == {"demo_mode": False}


@pytest.mark.asyncio
async def test_demo_switch_registered_in_demo_env(env_override) -> None:
    env_override["APP_ENV"] = "demo"
    get_settings.cache_clear()

    app = create_app()
    assert "/api/v1/auth/demo-switch" in app.openapi()["paths"]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        cfg = await client.get("/api/v1/auth/config")
        logout = await client.post("/api/v1/auth/logout")
    assert cfg.status_code == 200
    assert cfg.json() == {"demo_mode": True}
    assert logout.status_code == 200
    assert logout.json() == {"status": "logged_out"}
