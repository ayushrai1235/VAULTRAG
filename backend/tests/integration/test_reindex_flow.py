from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from qdrant_client.models import FieldCondition, Filter, MatchValue
from sqlalchemy import text

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.database import create_engine_and_sessionmaker
from app.main import create_app
from app.schemas.auth import AuthenticatedUser
from app.services.qdrant_client import QdrantService
from app.workers.ingestion import run_ingestion_pipeline
from tests.integration.helpers import FakeEmbeddingService, make_pdf_bytes, seed_tenant_and_users


@pytest.mark.asyncio
async def test_blue_green_reindex_promotes_v2_and_purges_v1_vectors() -> None:
    settings = get_settings()
    admin_engine, admin_factory = create_engine_and_sessionmaker(settings.DATABASE_URL_MIGRATIONS)
    app_engine, app_factory = create_engine_and_sessionmaker(settings.DATABASE_URL)
    collection = f"test_reidx_{uuid4().hex[:8]}"
    qdrant = QdrantService(collection_name=collection)
    seeded = await seed_tenant_and_users(admin_factory)
    tid, admin_id = seeded["tenant_id"], seeded["admin_id"]

    try:
        app = create_app()
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            user_id=admin_id, email="admin@test.local", is_platform_operator=False, active_tenant_id=tid
        )
        pdf_bytes = make_pdf_bytes(["Versioned compliance rules require dual approval for wire transfers."])

        with patch("app.api.v1.documents.enqueue_ingestion_job", new=AsyncMock()):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                up = await client.post(
                    "/api/v1/documents/upload",
                    headers={"Idempotency-Key": f"up-{uuid4().hex[:8]}"},
                    files={"file": ("rules.pdf", pdf_bytes, "application/pdf")},
                )
                assert up.status_code == 202
                doc_id = UUID(up.json()["doc_id"])
                job1_id = UUID(up.json()["job_id"])

                async with app_factory() as session, session.begin():
                    await run_ingestion_pipeline(
                        session,
                        job_id=job1_id,
                        tenant_id=tid,
                        embedding_service=FakeEmbeddingService(),
                        qdrant_service=qdrant,
                    )

                reidx = await client.post(f"/api/v1/documents/{doc_id}/reindex")
                assert reidx.status_code == 202
                job2_id = UUID(reidx.json()["job_id"])

                async with app_factory() as session, session.begin():
                    await run_ingestion_pipeline(
                        session,
                        job_id=job2_id,
                        tenant_id=tid,
                        embedding_service=FakeEmbeddingService(),
                        qdrant_service=qdrant,
                    )

        v1_count = (
            await qdrant.client.count(
                collection_name=collection,
                count_filter=Filter(
                    must=[
                        FieldCondition(key="doc_id", match=MatchValue(value=str(doc_id))),
                        FieldCondition(key="document_version", match=MatchValue(value=1)),
                    ]
                ),
                exact=True,
            )
        ).count
        v2_count = (
            await qdrant.client.count(
                collection_name=collection,
                count_filter=Filter(
                    must=[
                        FieldCondition(key="doc_id", match=MatchValue(value=str(doc_id))),
                        FieldCondition(key="document_version", match=MatchValue(value=2)),
                    ]
                ),
                exact=True,
            )
        ).count
        assert v1_count == 0
        assert v2_count == 1
    finally:
        if await qdrant.client.collection_exists(collection):
            await qdrant.client.delete_collection(collection)
        await qdrant.close()
        async with admin_factory() as session, session.begin():
            await session.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tid})
            await session.execute(text("DELETE FROM users WHERE id IN (:u1, :u2, :u3)"), {"u1": seeded["admin_id"], "u2": seeded["hr_id"], "u3": seeded["public_id"]})
        await admin_engine.dispose()
        await app_engine.dispose()
