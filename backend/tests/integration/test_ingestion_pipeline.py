from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.database import create_engine_and_sessionmaker, set_tenant_context
from app.main import create_app
from app.models.chunk import DocumentChunk
from app.models.document import Document
from app.models.job import IngestionJob
from app.schemas.auth import AuthenticatedUser
from app.services.qdrant_client import QdrantService
from app.workers.ingestion import run_ingestion_pipeline
from tests.integration.helpers import FakeEmbeddingService, make_pdf_bytes, seed_tenant_and_users


@pytest.mark.asyncio
async def test_upload_and_ingestion_pipeline_end_to_end() -> None:
    settings = get_settings()
    admin_engine, admin_factory = create_engine_and_sessionmaker(settings.DATABASE_URL_MIGRATIONS)
    app_engine, app_factory = create_engine_and_sessionmaker(settings.DATABASE_URL)
    collection = f"test_ing_{uuid4().hex[:8]}"
    qdrant = QdrantService(collection_name=collection)
    seeded = await seed_tenant_and_users(admin_factory)
    tid, admin_id = seeded["tenant_id"], seeded["admin_id"]

    try:
        app = create_app()
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            user_id=admin_id, email="admin@test.local", is_platform_operator=False, active_tenant_id=tid
        )

        pdf_bytes = make_pdf_bytes(
            [
                "VaultRAG security policy mandates server-derived tenant isolation on every query. " * 2,
                "All approved remote employees receive a monthly home-office stipend of five hundred dollars. " * 2,
            ]
        )

        with patch("app.api.v1.documents.enqueue_ingestion_job", new=AsyncMock()):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                resp = await client.post(
                    "/api/v1/documents/upload",
                    headers={"Idempotency-Key": f"idem-{uuid4().hex[:8]}"},
                    files={"file": ("policy.pdf", pdf_bytes, "application/pdf")},
                    data={"title": "Security & Stipend Policy"},
                )
        assert resp.status_code == 202
        payload = resp.json()
        doc_id = UUID(payload["doc_id"])
        job_id = UUID(payload["job_id"])

        async with app_factory() as session, session.begin():
            await run_ingestion_pipeline(
                session,
                job_id=job_id,
                tenant_id=tid,
                embedding_service=FakeEmbeddingService(),
                qdrant_service=qdrant,
            )

        async with app_factory() as session, session.begin():
            await set_tenant_context(session, str(tid))
            doc = (await session.execute(select(Document).where(Document.id == doc_id))).scalar_one()
            job = (await session.execute(select(IngestionJob).where(IngestionJob.id == job_id))).scalar_one()
            chunks = (await session.execute(select(DocumentChunk).where(DocumentChunk.document_id == doc_id))).scalars().all()

        assert doc.status == "indexed"
        assert doc.active_version == 1
        assert doc.total_pages == 2
        assert doc.chunk_count == 2
        assert job.status == "completed"
        assert len(chunks) == 2
        assert chunks[0].page_number == 1
        assert chunks[1].page_number == 2
    finally:
        if await qdrant.client.collection_exists(collection):
            await qdrant.client.delete_collection(collection)
        await qdrant.close()
        async with admin_factory() as session, session.begin():
            await session.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tid})
            await session.execute(text("DELETE FROM users WHERE id IN (:u1, :u2, :u3)"), {"u1": seeded["admin_id"], "u2": seeded["hr_id"], "u3": seeded["public_id"]})
        await admin_engine.dispose()
        await app_engine.dispose()
