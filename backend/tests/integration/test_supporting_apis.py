from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.api.deps import get_current_user
from app.api.v1.chat import get_orchestrator
from app.core.config import get_settings
from app.core.database import create_engine_and_sessionmaker, set_tenant_context
from app.main import create_app
from app.models.document import Document
from app.models.job import IngestionJob
from app.schemas.auth import AuthenticatedUser
from app.services.orchestrator import QueryOrchestrator
from app.services.qdrant_client import QdrantService
from app.services.retrieval import RetrievalService
from app.workers.reconciliation import reconcile_tenant
from tests.integration.helpers import (
    FakeEmbeddingService,
    FakeRerankingService,
    FakeSemanticVerifier,
    seed_indexed_doc,
    seed_tenant_and_users,
)


@pytest.mark.asyncio
async def test_tenants_conversations_jobs_evals_and_reconciliation() -> None:
    settings = get_settings()
    admin_engine, admin_factory = create_engine_and_sessionmaker(settings.DATABASE_URL_MIGRATIONS)
    app_engine, app_factory = create_engine_and_sessionmaker(settings.DATABASE_URL)
    collection = f"test_supp_{uuid4().hex[:8]}"
    qdrant = QdrantService(collection_name=collection)
    seeded = await seed_tenant_and_users(admin_factory)
    tid, admin_id, public_id = seeded["tenant_id"], seeded["admin_id"], seeded["public_id"]
    other_tid = uuid4()

    try:
        await seed_indexed_doc(
            admin_factory,
            qdrant,
            tenant_id=tid,
            owner_id=admin_id,
            title="SOP.pdf",
            pages=["Daily backups run at midnight UTC across all regions."],
            roles=["public"],
        )

        orchestrator = QueryOrchestrator(
            retrieval=RetrievalService(qdrant=qdrant, embedder=FakeEmbeddingService()),
            reranker=FakeRerankingService(),
            sem_verifier=FakeSemanticVerifier(),
        )
        app = create_app()
        active_user = AuthenticatedUser(
            user_id=admin_id, email="admin@test.local", is_platform_operator=False, active_tenant_id=tid
        )
        app.dependency_overrides[get_current_user] = lambda: active_user
        app.dependency_overrides[get_orchestrator] = lambda: orchestrator

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            # 1. Tenants list + activate + cross-tenant 404
            t_list = await client.get("/api/v1/tenants")
            assert t_list.status_code == 200
            assert len(t_list.json()) == 1

            t_act = await client.post(f"/api/v1/tenants/{tid}/activate")
            assert t_act.status_code == 200
            assert t_act.json()["access_token"]

            t_404 = await client.post(f"/api/v1/tenants/{other_tid}/activate")
            assert t_404.status_code == 404

            # 2. Conversations + Messages + cross-user 404
            q_resp = await client.post(
                "/api/v1/chat/query",
                headers={"Accept": "application/json"},
                json={"query": "When do daily backups run?"},
            )
            conv_id = q_resp.json()["conversation_id"]

            convs = await client.get("/api/v1/conversations")
            assert convs.status_code == 200
            assert any(c["id"] == conv_id for c in convs.json())

            msgs = await client.get(f"/api/v1/conversations/{conv_id}/messages")
            assert msgs.status_code == 200
            assert len(msgs.json()) == 2

            active_user = AuthenticatedUser(
                user_id=public_id, email="pub@test.local", is_platform_operator=False, active_tenant_id=tid
            )
            conv_404 = await client.get(f"/api/v1/conversations/{conv_id}")
            assert conv_404.status_code == 404

            # 3. Jobs & Evals (Admin)
            active_user = AuthenticatedUser(
                user_id=admin_id, email="admin@test.local", is_platform_operator=False, active_tenant_id=tid
            )
            job_id = uuid4()
            stale_doc_id = uuid4()
            async with admin_factory() as session, session.begin():
                await set_tenant_context(session, str(tid))
                session.add(
                    Document(
                        id=stale_doc_id,
                        tenant_id=tid,
                        owner_id=admin_id,
                        title="OldDeleted.pdf",
                        mime_type="application/pdf",
                        storage_path="/tmp/old.pdf",
                        content_hash="c" * 64,
                        status="deleting",
                        deleted_at=datetime.now(UTC) - timedelta(minutes=10),
                    )
                )
                await session.flush()
                session.add(
                    IngestionJob(
                        id=job_id,
                        tenant_id=tid,
                        document_id=stale_doc_id,
                        target_version=1,
                        job_type="ingest",
                        status="failed",
                        stage="parsing",
                        attempts=1,
                        idempotency_key=f"job-{job_id.hex[:8]}",
                    )
                )

            jobs_resp = await client.get("/api/v1/jobs")
            assert jobs_resp.status_code == 200
            assert jobs_resp.json()["total"] >= 1

            with patch("app.api.v1.jobs.enqueue_ingestion_job", new=AsyncMock()):
                retry_resp = await client.post(f"/api/v1/jobs/{job_id}/retry")
            assert retry_resp.status_code == 200
            assert retry_resp.json()["status"] == "queued"

            with patch("app.api.v1.evals.enqueue_eval_job", new=AsyncMock(return_value=None)):
                ev_create = await client.post(
                    "/api/v1/evals/run",
                    json={"dataset": "ci_smoke_v1", "pipeline_mode": "E7", "split": "ci_smoke"},
                )
            assert ev_create.status_code == 202
            run_id = ev_create.json()["run_id"]
            ev_get = await client.get(f"/api/v1/evals/{run_id}")
            assert ev_get.status_code == 200
            assert ev_get.json()["status"] == "running"

        # 4. Reconciliation sweeper with vaultrag_app RLS context
        async with app_factory() as session, session.begin():
            stats = await reconcile_tenant(session, tid, qdrant)
            assert stats["purged_deleted"] == 1
    finally:
        if await qdrant.client.collection_exists(collection):
            await qdrant.client.delete_collection(collection)
        await qdrant.close()
        async with admin_factory() as session, session.begin():
            await session.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tid})
            await session.execute(text("DELETE FROM users WHERE id IN (:u1, :u2, :u3)"), {"u1": seeded["admin_id"], "u2": seeded["hr_id"], "u3": seeded["public_id"]})
        await admin_engine.dispose()
        await app_engine.dispose()
