from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.api.deps import get_current_user
from app.api.v1.chat import get_orchestrator
from app.core.config import get_settings
from app.core.database import create_engine_and_sessionmaker
from app.core.security import hash_password
from app.main import create_app
from app.models.membership import TenantMembership
from app.models.tenant import Tenant
from app.models.user import User
from app.schemas.auth import AuthenticatedUser
from app.services.orchestrator import QueryOrchestrator
from app.services.qdrant_client import QdrantService
from app.services.retrieval import RetrievalService
from tests.integration.helpers import (
    FakeEmbeddingService,
    FakeRerankingService,
    FakeSemanticVerifier,
    seed_indexed_doc,
)


@pytest.mark.asyncio
async def test_cross_tenant_queries_and_direct_reads_yield_zero_leaks() -> None:
    settings = get_settings()
    admin_engine, admin_factory = create_engine_and_sessionmaker(settings.DATABASE_URL_MIGRATIONS)
    collection = f"test_xt_{uuid4().hex[:8]}"
    qdrant = QdrantService(collection_name=collection)

    t_acme, t_globex = uuid4(), uuid4()
    u_acme, u_globex = uuid4(), uuid4()

    try:
        async with admin_factory() as session, session.begin():
            session.add_all(
                [
                    Tenant(id=t_acme, name="Acme XT", slug=f"acme-xt-{t_acme.hex[:6]}"),
                    Tenant(id=t_globex, name="Globex XT", slug=f"globex-xt-{t_globex.hex[:6]}"),
                    User(id=u_acme, email=f"a-{u_acme.hex[:6]}@xt.test", password_hash=hash_password("P1!")),
                    User(id=u_globex, email=f"g-{u_globex.hex[:6]}@xt.test", password_hash=hash_password("P2!")),
                ]
            )
            await session.flush()
            session.add_all(
                [
                    TenantMembership(tenant_id=t_acme, user_id=u_acme, roles=["admin", "public"], is_tenant_admin=True, status="active"),
                    TenantMembership(tenant_id=t_globex, user_id=u_globex, roles=["admin", "public"], is_tenant_admin=True, status="active"),
                ]
            )

        globex_doc_id = await seed_indexed_doc(
            admin_factory,
            qdrant,
            tenant_id=t_globex,
            owner_id=u_globex,
            title="Globex_Secrets.pdf",
            pages=["Project Hyperion achieves 1.4ms latency under codename GLX-HYP-09."],
            roles=["public"],
        )

        orchestrator = QueryOrchestrator(
            retrieval=RetrievalService(qdrant=qdrant, embedder=FakeEmbeddingService()),
            reranker=FakeRerankingService(),
            sem_verifier=FakeSemanticVerifier(),
        )
        app = create_app()
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            user_id=u_acme, email="a@xt.test", is_platform_operator=False, active_tenant_id=t_acme
        )
        app.dependency_overrides[get_orchestrator] = lambda: orchestrator

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            q_resp = await client.post(
                "/api/v1/chat/query",
                headers={"Accept": "application/json"},
                json={"query": "What is Project Hyperion codename GLX-HYP-09 latency?"},
            )
            assert q_resp.status_code == 200
            body = q_resp.json()
            assert body["abstained"] is True
            assert body["claims"] == []

            doc_resp = await client.get(f"/api/v1/documents/{globex_doc_id}/page/1")
            assert doc_resp.status_code == 404
            assert doc_resp.json() == {"detail": "Resource not found"}
    finally:
        if await qdrant.client.collection_exists(collection):
            await qdrant.client.delete_collection(collection)
        await qdrant.close()
        async with admin_factory() as session, session.begin():
            await session.execute(text("DELETE FROM tenants WHERE id IN (:t1, :t2)"), {"t1": t_acme, "t2": t_globex})
            await session.execute(text("DELETE FROM users WHERE id IN (:u1, :u2)"), {"u1": u_acme, "u2": u_globex})
        await admin_engine.dispose()
