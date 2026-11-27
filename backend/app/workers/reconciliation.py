from datetime import UTC, datetime, timedelta
from uuid import UUID

from qdrant_client.models import Condition, FieldCondition, Filter, MatchValue
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory, set_tenant_context
from app.models.document import Document
from app.models.tenant import Tenant
from app.services.qdrant_client import QdrantService
from app.services.storage import delete_document_dir


async def reconcile_tenant(
    session: AsyncSession, tenant_id: UUID, qdrant: QdrantService
) -> dict[str, int]:
    """Reconcile orphaned Qdrant points and stale deletions for a single tenant."""
    await set_tenant_context(session, str(tenant_id))
    cutoff = datetime.now(UTC) - timedelta(minutes=5)
    purged_deleted = 0
    cleaned_failed = 0
    cleaned_stale_versions = 0

    # 1. Documents stuck in 'deleting' older than 5 minutes
    deleting_docs = (
        await session.execute(
            select(Document).where(
                Document.tenant_id == tenant_id,
                Document.status == "deleting",
                Document.deleted_at.is_not(None),
                Document.deleted_at < cutoff,
            )
        )
    ).scalars().all()
    for doc in deleting_docs:
        await qdrant.delete_by_doc(tenant_id=str(tenant_id), doc_id=str(doc.id))
        delete_document_dir(tenant_id, doc.id)
        await session.execute(delete(Document).where(Document.id == doc.id))
        purged_deleted += 1

    # 2. Failed documents -> ensure no partial vectors remain
    failed_docs = (
        await session.execute(
            select(Document).where(
                Document.tenant_id == tenant_id,
                Document.status == "failed",
                Document.active_version == 0,
            )
        )
    ).scalars().all()
    for doc in failed_docs:
        await qdrant.delete_by_doc(tenant_id=str(tenant_id), doc_id=str(doc.id))
        cleaned_failed += 1

    # 3. Indexed documents -> purge points whose document_version != active_version
    indexed_docs = (
        await session.execute(
            select(Document).where(
                Document.tenant_id == tenant_id,
                Document.status == "indexed",
                Document.active_version > 0,
            )
        )
    ).scalars().all()
    for doc in indexed_docs:
        conds: list[Condition] = [
            FieldCondition(key="tenant_id", match=MatchValue(value=str(tenant_id))),
            FieldCondition(key="doc_id", match=MatchValue(value=str(doc.id))),
        ]
        stale_filter = Filter(
            must=conds,
            must_not=[
                FieldCondition(
                    key="document_version", match=MatchValue(value=doc.active_version)
                )
            ],
        )
        await qdrant.client.delete(
            collection_name=qdrant.collection_name,
            points_selector=stale_filter,
            wait=True,
        )
        cleaned_stale_versions += 1

    return {
        "purged_deleted": purged_deleted,
        "cleaned_failed": cleaned_failed,
        "checked_indexed": cleaned_stale_versions,
    }


async def reconcile(ctx: dict) -> dict[str, int]:
    """Periodic Arq cron sweeper iterating tenants with per-tenant RLS context."""
    qdrant = QdrantService()
    totals = {"purged_deleted": 0, "cleaned_failed": 0, "checked_indexed": 0}
    try:
        async with async_session_factory() as session:
            tenant_ids = list((await session.execute(select(Tenant.id))).scalars().all())

        for tid in tenant_ids:
            async with async_session_factory() as session, session.begin():
                stats = await reconcile_tenant(session, tid, qdrant)
                for key, val in stats.items():
                    totals[key] += val
    finally:
        await qdrant.close()
    return totals
