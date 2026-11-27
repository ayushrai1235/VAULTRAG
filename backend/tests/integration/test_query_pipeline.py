import json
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
async def test_query_pipeline_sse_and_json_verified_citations() -> None:
    settings = get_settings()
    admin_engine, admin_factory = create_engine_and_sessionmaker(settings.DATABASE_URL_MIGRATIONS)
    collection = f"test_query_{uuid4().hex[:8]}"
    qdrant = QdrantService(collection_name=collection)
    seeded = await seed_tenant_and_users(admin_factory)
    tid, admin_id, public_id = seeded["tenant_id"], seeded["admin_id"], seeded["public_id"]

    try:
        doc_id = await seed_indexed_doc(
            admin_factory,
            qdrant,
            tenant_id=tid,
            owner_id=admin_id,
            title="Employee_Handbook.pdf",
            pages=[
                "Full-time employees receive 21 days of paid annual leave per calendar year.",
                "Travel expenses require receipts submitted within 14 days.",
            ],
            roles=["public"],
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
            # 1. JSON mode
            resp_json = await client.post(
                "/api/v1/chat/query",
                headers={"Accept": "application/json"},
                json={"query": "How many days of paid annual leave do employees receive?"},
            )
            assert resp_json.status_code == 200
            data = resp_json.json()
            assert data["abstained"] is False
            assert len(data["claims"]) >= 1
            assert data["claims"][0]["status"] == "verified"
            assert data["claims"][0]["citations"][0]["doc_id"] == str(doc_id)
            assert data["claims"][0]["citations"][0]["page_number"] == 1

            # 2. SSE streaming mode (multi-turn follow-up on same conversation)
            resp_sse = await client.post(
                "/api/v1/chat/query",
                json={
                    "query": "What about annual leave days?",
                    "conversation_id": data["conversation_id"],
                },
            )
            assert resp_sse.status_code == 200
            assert "text/event-stream" in resp_sse.headers["content-type"]
            body = resp_sse.text
            assert "event: stage" in body
            assert "event: final" in body
            final_line = [ln for ln in body.splitlines() if ln.startswith("data: ")][-1]
            final_payload = json.loads(final_line.removeprefix("data: "))
            assert final_payload["trace"]["rewritten_query"] is not None
            assert final_payload["abstained"] is False
    finally:
        if await qdrant.client.collection_exists(collection):
            await qdrant.client.delete_collection(collection)
        await qdrant.close()
        async with admin_factory() as session, session.begin():
            await session.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tid})
            await session.execute(text("DELETE FROM users WHERE id IN (:u1, :u2, :u3)"), {"u1": seeded["admin_id"], "u2": seeded["hr_id"], "u3": seeded["public_id"]})
        await admin_engine.dispose()
