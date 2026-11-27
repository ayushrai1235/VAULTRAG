from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.api.deps import get_current_user
from app.api.v1.chat import get_orchestrator
from app.core.config import get_settings
from app.core.database import create_engine_and_sessionmaker
from app.main import create_app
from app.schemas.auth import AuthenticatedUser
from app.services.orchestrator import QueryOrchestrator
from app.services.qdrant_client import QdrantService
from app.services.retrieval import RetrievalService
from tests.integration.helpers import (
    FakeEmbeddingService,
    FakeRerankingService,
    FakeSemanticVerifier,
    seed_indexed_doc,
    seed_tenant_and_users,
)


@pytest.mark.asyncio
async def test_permission_revocation_takes_effect_immediately_on_next_query() -> None:
    """Even without Qdrant payload sync, PG live recheck blocks revoked docs on next query."""
    settings = get_settings()
    admin_engine, admin_factory = create_engine_and_sessionmaker(settings.DATABASE_URL_MIGRATIONS)
    collection = f"test_rev_{uuid4().hex[:8]}"
    qdrant = QdrantService(collection_name=collection)
    seeded = await seed_tenant_and_users(admin_factory)
    tid, admin_id, hr_id = seeded["tenant_id"], seeded["admin_id"], seeded["hr_id"]

    try:
        doc_id = await seed_indexed_doc(
            admin_factory,
            qdrant,
            tenant_id=tid,
            owner_id=admin_id,
            title="HR_Compensation.pdf",
            pages=["HR salary bands are reviewed every October for fairness."],
            roles=["hr"],
        )

        orchestrator = QueryOrchestrator(
            retrieval=RetrievalService(qdrant=qdrant, embedder=FakeEmbeddingService()),
            reranker=FakeRerankingService(),
            sem_verifier=FakeSemanticVerifier(),
        )
        app = create_app()
        current_uid = hr_id
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            user_id=current_uid, email="u@test.local", is_platform_operator=False, active_tenant_id=tid
        )
        app.dependency_overrides[get_orchestrator] = lambda: orchestrator

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            # 1. HR user can query the HR doc
            r1 = await client.post(
                "/api/v1/chat/query",
                headers={"Accept": "application/json"},
                json={"query": "When are HR salary bands reviewed?"},
            )
            assert r1.status_code == 200
            assert r1.json()["abstained"] is False

            # 2. Admin restricts doc to role:admin (with Qdrant ACL sync mocked/not yet run)
            current_uid = admin_id
            with patch("app.api.v1.documents.enqueue_acl_sync_job", new=AsyncMock()):
                patch_resp = await client.patch(
                    f"/api/v1/documents/{doc_id}/permissions",
                    json={"permissions": [{"subject_type": "role", "subject_id": "admin", "permission": "read"}]},
                )
            assert patch_resp.status_code == 200

            # 3. HR user queries immediately -> PG recheck drops chunk -> abstained!
            current_uid = hr_id
            r2 = await client.post(
                "/api/v1/chat/query",
                headers={"Accept": "application/json"},
                json={"query": "When are HR salary bands reviewed?"},
            )
            assert r2.status_code == 200
            assert r2.json()["abstained"] is True
            assert r2.json()["claims"] == []
    finally:
        if await qdrant.client.collection_exists(collection):
            await qdrant.client.delete_collection(collection)
        await qdrant.close()
        async with admin_factory() as session, session.begin():
            await session.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tid})
            await session.execute(text("DELETE FROM users WHERE id IN (:u1, :u2, :u3)"), {"u1": seeded["admin_id"], "u2": seeded["hr_id"], "u3": seeded["public_id"]})
        await admin_engine.dispose()
