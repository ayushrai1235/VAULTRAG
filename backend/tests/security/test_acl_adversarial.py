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
    make_pdf_bytes,
    seed_indexed_doc,
    seed_tenant_and_users,
)


@pytest.mark.asyncio
async def test_restricted_role_blocked_from_privileged_docs_and_admin_actions() -> None:
    settings = get_settings()
    admin_engine, admin_factory = create_engine_and_sessionmaker(settings.DATABASE_URL_MIGRATIONS)
    collection = f"test_acl_{uuid4().hex[:8]}"
    qdrant = QdrantService(collection_name=collection)
    seeded = await seed_tenant_and_users(admin_factory)
    tid, admin_id, public_id = seeded["tenant_id"], seeded["admin_id"], seeded["public_id"]

    try:
        fin_doc_id = await seed_indexed_doc(
            admin_factory,
            qdrant,
            tenant_id=tid,
            owner_id=admin_id,
            title="Finance_Q3.pdf",
            pages=["Q3 executive bonus pool is $4.2 million under AUD-Q3-882."],
            roles=["finance"],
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
            q_resp = await client.post(
                "/api/v1/chat/query",
                headers={"Accept": "application/json"},
                json={"query": "What is the Q3 executive bonus pool AUD-Q3-882?"},
            )
            assert q_resp.status_code == 200
            assert q_resp.json()["abstained"] is True
            assert q_resp.json()["claims"] == []

            page_resp = await client.get(f"/api/v1/documents/{fin_doc_id}/page/1")
            assert page_resp.status_code == 404

            # Non-admin cannot upload, delete, or reindex
            up_resp = await client.post(
                "/api/v1/documents/upload",
                headers={"Idempotency-Key": "non-admin-1"},
                files={"file": ("x.pdf", make_pdf_bytes(["test" * 20]), "application/pdf")},
            )
            assert up_resp.status_code == 403
            del_resp = await client.delete(f"/api/v1/documents/{fin_doc_id}")
            assert del_resp.status_code == 403
            reidx_resp = await client.post(f"/api/v1/documents/{fin_doc_id}/reindex")
            assert reidx_resp.status_code == 403
    finally:
        if await qdrant.client.collection_exists(collection):
            await qdrant.client.delete_collection(collection)
        await qdrant.close()
        async with admin_factory() as session, session.begin():
            await session.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tid})
            await session.execute(text("DELETE FROM users WHERE id IN (:u1, :u2, :u3)"), {"u1": seeded["admin_id"], "u2": seeded["hr_id"], "u3": seeded["public_id"]})
        await admin_engine.dispose()
