from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from app.api.deps import get_current_user
from app.api.v1.chat import get_orchestrator
from app.core.config import get_settings
from app.core.database import create_engine_and_sessionmaker, set_tenant_context
from app.main import create_app
from app.models.membership import TenantMembership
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
async def test_membership_revocation_immediately_blocks_queries_and_citations() -> None:
    settings = get_settings()
    admin_engine, admin_factory = create_engine_and_sessionmaker(settings.DATABASE_URL_MIGRATIONS)
    collection = f"test_srev_{uuid4().hex[:8]}"
    qdrant = QdrantService(collection_name=collection)
    seeded = await seed_tenant_and_users(admin_factory)
    tid, admin_id, hr_id = seeded["tenant_id"], seeded["admin_id"], seeded["hr_id"]

    try:
        doc_id = await seed_indexed_doc(
            admin_factory,
            qdrant,
            tenant_id=tid,
            owner_id=admin_id,
            title="HR_Private.pdf",
            pages=["HR bonus adjustment policy applies annually."],
            roles=["hr"],
        )

        orchestrator = QueryOrchestrator(
            retrieval=RetrievalService(qdrant=qdrant, embedder=FakeEmbeddingService()),
            reranker=FakeRerankingService(),
            sem_verifier=FakeSemanticVerifier(),
        )
        app = create_app()
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            user_id=hr_id, email="hr@test.local", is_platform_operator=False, active_tenant_id=tid
        )
        app.dependency_overrides[get_orchestrator] = lambda: orchestrator

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            r_ok = await client.post(
                "/api/v1/chat/query",
                headers={"Accept": "application/json"},
                json={"query": "When does HR bonus adjustment policy apply?"},
            )
            assert r_ok.status_code == 200
            assert r_ok.json()["abstained"] is False

            # Revoke HR user's tenant membership entirely
            async with admin_factory() as session, session.begin():
                await set_tenant_context(session, str(tid))
                mem = (
                    await session.execute(
                        select(TenantMembership).where(
                            TenantMembership.tenant_id == tid,
                            TenantMembership.user_id == hr_id,
                        )
                    )
                ).scalar_one()
                mem.status = "revoked"

            # Next query and historical citation click must immediately fail
            r_blocked = await client.post(
                "/api/v1/chat/query",
                headers={"Accept": "application/json"},
                json={"query": "When does HR bonus adjustment policy apply?"},
            )
            assert r_blocked.status_code == 403

            p_blocked = await client.get(f"/api/v1/documents/{doc_id}/page/1")
            assert p_blocked.status_code == 403
    finally:
        if await qdrant.client.collection_exists(collection):
            await qdrant.client.delete_collection(collection)
        await qdrant.close()
        async with admin_factory() as session, session.begin():
            await session.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tid})
            await session.execute(text("DELETE FROM users WHERE id IN (:u1, :u2, :u3)"), {"u1": seeded["admin_id"], "u2": seeded["hr_id"], "u3": seeded["public_id"]})
        await admin_engine.dispose()
