from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.database import create_engine_and_sessionmaker, set_tenant_context
from app.main import create_app
from app.models.audit import AuditLog
from app.schemas.auth import AuthenticatedUser
from app.services.qdrant_client import QdrantService
from tests.integration.helpers import seed_indexed_doc, seed_tenant_and_users


@pytest.mark.asyncio
async def test_historical_citation_page_returns_404_and_logs_denial_after_revocation() -> None:
    settings = get_settings()
    admin_engine, admin_factory = create_engine_and_sessionmaker(settings.DATABASE_URL_MIGRATIONS)
    app_engine, app_factory = create_engine_and_sessionmaker(settings.DATABASE_URL)
    collection = f"test_cit_{uuid4().hex[:8]}"
    qdrant = QdrantService(collection_name=collection)
    seeded = await seed_tenant_and_users(admin_factory)
    tid, admin_id, hr_id = seeded["tenant_id"], seeded["admin_id"], seeded["hr_id"]

    try:
        doc_id = await seed_indexed_doc(
            admin_factory,
            qdrant,
            tenant_id=tid,
            owner_id=admin_id,
            title="HR_Audit.pdf",
            pages=["Page one HR audit details."],
            roles=["hr"],
        )

        app = create_app()
        current_uid = hr_id
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            user_id=current_uid, email="u@test.local", is_platform_operator=False, active_tenant_id=tid
        )

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            ok_resp = await client.get(f"/api/v1/documents/{doc_id}/page/1")
            assert ok_resp.status_code == 200
            assert ok_resp.json()["chunks"][0]["raw_text"] == "Page one HR audit details."

            # Revoke HR access
            current_uid = admin_id
            with patch("app.api.v1.documents.enqueue_acl_sync_job", new=AsyncMock()):
                await client.patch(
                    f"/api/v1/documents/{doc_id}/permissions",
                    json={"permissions": [{"subject_type": "role", "subject_id": "admin", "permission": "read"}]},
                )

            # Historical citation click by HR user must return 404
            current_uid = hr_id
            denied_resp = await client.get(f"/api/v1/documents/{doc_id}/page/1")
            assert denied_resp.status_code == 404
            assert denied_resp.json() == {"detail": "Resource not found"}

        async with app_factory() as session, session.begin():
            await set_tenant_context(session, str(tid))
            logs = (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.tenant_id == tid,
                        AuditLog.actor_user_id == hr_id,
                        AuditLog.action == "authz_denied",
                    )
                )
            ).scalars().all()
            assert len(logs) == 1
            assert logs[0].outcome == "deny"
    finally:
        if await qdrant.client.collection_exists(collection):
            await qdrant.client.delete_collection(collection)
        await qdrant.close()
        async with admin_factory() as session, session.begin():
            await session.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tid})
            await session.execute(text("DELETE FROM users WHERE id IN (:u1, :u2, :u3)"), {"u1": seeded["admin_id"], "u2": seeded["hr_id"], "u3": seeded["public_id"]})
        await admin_engine.dispose()
        await app_engine.dispose()
