import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.main import create_app


@pytest.mark.asyncio
async def test_demo_switch_disabled_in_production(env_override) -> None:
    env_override["APP_ENV"] = "production"
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.post(
            "/api/v1/auth/demo-switch",
            json={"demo_persona_id": "acme_admin"},
        )
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_demo_switch_registered_in_demo_env(env_override) -> None:
    env_override["APP_ENV"] = "demo"
    get_settings.cache_clear()

    app = create_app()
    assert "/api/v1/auth/demo-switch" in app.openapi()["paths"]
