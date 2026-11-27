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
async def test_conflicting_authorized_sources_disclosed_side_by_side() -> None:
    settings = get_settings()
    admin_engine, admin_factory = create_engine_and_sessionmaker(settings.DATABASE_URL_MIGRATIONS)
    collection = f"test_conf_{uuid4().hex[:8]}"
    qdrant = QdrantService(collection_name=collection)
    seeded = await seed_tenant_and_users(admin_factory)
    tid, admin_id, public_id = seeded["tenant_id"], seeded["admin_id"], seeded["public_id"]

    try:
        await seed_indexed_doc(
            admin_factory,
            qdrant,
            tenant_id=tid,
            owner_id=admin_id,
            title="Leave_Policy_v1.pdf",
            pages=["Annual paid leave allowance is 15 days for full-time staff."],
            roles=["public"],
            version=1,
        )
        await seed_indexed_doc(
            admin_factory,
            qdrant,
            tenant_id=tid,
            owner_id=admin_id,
            title="Leave_Policy_v2.pdf",
            pages=["Annual paid leave allowance is 21 days for full-time staff."],
            roles=["public"],
            version=2,
        )

        orchestrator = QueryOrchestrator(
            retrieval=RetrievalService(qdrant=qdrant, embedder=FakeEmbeddingService()),
            reranker=FakeRerankingService(),
            sem_verifier=FakeSemanticVerifier(),
        )
        app = create_app()
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            user_id=public_id, email="pub@test.local", is_platform_operator=False, active_tenant_id=tid
        )
        app.dependency_overrides[get_orchestrator] = lambda: orchestrator

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            resp = await client.post(
                "/api/v1/chat/query",
                headers={"Accept": "application/json"},
                json={"query": "What is the annual paid leave allowance?"},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["abstained"] is False
        assert body["has_conflicting_sources"] is True
        assert len(body["claims"]) == 2
        assert all(c["status"] == "conflicting_evidence" for c in body["claims"])
        assert body["claims"][0]["conflict_group_id"] == body["claims"][1]["conflict_group_id"]
    finally:
        if await qdrant.client.collection_exists(collection):
            await qdrant.client.delete_collection(collection)
        await qdrant.close()
        async with admin_factory() as session, session.begin():
            await session.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tid})
            await session.execute(text("DELETE FROM users WHERE id IN (:u1, :u2, :u3)"), {"u1": seeded["admin_id"], "u2": seeded["hr_id"], "u3": seeded["public_id"]})
        await admin_engine.dispose()
