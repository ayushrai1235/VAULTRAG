from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import async_session_factory, set_tenant_context
from app.models.chunk import DocumentChunk
from app.models.document import Document
from app.models.job import IngestionJob
from app.models.permission import DocumentPermission
from app.services.chunking import CHUNKING_VERSION, chunk_document
from app.services.embeddings import EmbeddingService
from app.services.indexing import IndexingService
from app.services.parsing import PARSER_VERSION, parse_markdown, parse_pdf
from app.services.qdrant_client import QdrantService
from app.services.storage import delete_document_dir


async def _build_acl_tokens(
    session: AsyncSession, tenant_id: UUID, doc_id: UUID
) -> list[str]:
    perms = (
        await session.execute(
            select(DocumentPermission).where(
                DocumentPermission.tenant_id == tenant_id,
                DocumentPermission.document_id == doc_id,
            )
        )
    ).scalars().all()
    tokens = {
        f"{p.subject_type}:{p.subject_id}"
        for p in perms
        if p.permission in ("read", "manage")
    }
    return sorted(tokens) if tokens else ["role:public"]


async def run_ingestion_pipeline(
    session: AsyncSession,
    *,
    job_id: UUID,
    tenant_id: UUID,
    embedding_service: EmbeddingService | None = None,
    qdrant_service: QdrantService | None = None,
) -> None:
    """Execute the full idempotent ingestion state machine inside a tenant transaction."""
    settings = get_settings()
    await set_tenant_context(session, str(tenant_id))

    job = (
        await session.execute(select(IngestionJob).where(IngestionJob.id == job_id))
    ).scalar_one_or_none()
    if job is None:
        return

    doc = (
        await session.execute(select(Document).where(Document.id == job.document_id))
    ).scalar_one_or_none()
    if doc is None or doc.deleted_at is not None or doc.status == "deleting":
        job.status = "failed"
        job.error_detail = "Document deleted or missing before ingestion"
        await session.flush()
        return

    owns_qdrant = qdrant_service is None
    qdrant = qdrant_service or QdrantService()
    embedder = embedding_service or EmbeddingService()

    try:
        # 1. Parsing
        job.status = "running"
        job.stage = "parsing"
        job.attempts += 1
        doc.status = "parsing"
        await session.flush()

        if doc.mime_type == "application/pdf":
            parsed = await parse_pdf(doc.storage_path)
        else:
            parsed = await parse_markdown(doc.storage_path)

        if parsed.error_code is not None:
            doc.status = "failed"
            doc.error_code = parsed.error_code.value
            doc.error_message = parsed.error_message
            job.status = "failed"
            job.error_code = parsed.error_code.value
            job.error_detail = parsed.error_message
            await session.flush()
            return

        doc.language = parsed.language
        doc.total_pages = parsed.total_pages
        doc.parser_version = PARSER_VERSION

        # 2. Chunking
        job.stage = "chunking"
        doc.status = "chunking"
        await session.flush()

        target_version = job.target_version
        chunks = chunk_document(
            tenant_id=tenant_id,
            doc_id=doc.id,
            document_version=target_version,
            doc_title=doc.title,
            pages=parsed.pages,
            chunk_size=settings.CHUNK_SIZE_TOKENS,
            overlap=settings.CHUNK_OVERLAP_TOKENS,
        )

        # Idempotent PostgreSQL mirror replace for target_version
        await session.execute(
            delete(DocumentChunk).where(
                DocumentChunk.tenant_id == tenant_id,
                DocumentChunk.document_id == doc.id,
                DocumentChunk.document_version == target_version,
            )
        )
        for ch in chunks:
            session.add(
                DocumentChunk(
                    id=ch.chunk_id,
                    tenant_id=tenant_id,
                    document_id=doc.id,
                    document_version=target_version,
                    anchor_type=ch.anchor_type,
                    page_number=ch.page_number,
                    section_heading=ch.section_heading,
                    chunk_index=ch.chunk_index,
                    raw_text=ch.raw_text,
                    contextualized_text=ch.contextualized_text,
                    token_count=ch.token_count,
                )
            )
        await session.flush()

        # 3. Embedding (on contextualized_text)
        job.stage = "embedding"
        doc.status = "embedding"
        await session.flush()

        texts = [c.contextualized_text for c in chunks]
        dense_vecs = await embedder.embed_dense(texts)
        sparse_vecs = await embedder.embed_sparse(texts)

        # 4. Blue-Green Indexing + Count Verification
        job.stage = "indexing"
        doc.status = "indexing"
        await session.flush()

        acl_tokens = await _build_acl_tokens(session, tenant_id, doc.id)
        indexer = IndexingService(qdrant)
        indexed_count = await indexer.index_document(
            tenant_id=tenant_id,
            doc_id=doc.id,
            doc_title=doc.title,
            target_version=target_version,
            chunks=chunks,
            dense_vecs=dense_vecs,
            sparse_vecs=sparse_vecs,
            acl_tokens=acl_tokens,
        )

        # 5. Atomic Promotion in PostgreSQL
        doc.active_version = target_version
        doc.status = "indexed"
        doc.chunk_count = indexed_count
        doc.chunking_version = CHUNKING_VERSION
        doc.embedding_model_version = settings.DENSE_EMBEDDING_MODEL
        doc.error_code = None
        doc.error_message = None
        doc.last_indexed_at = datetime.now(UTC)

        job.status = "completed"
        job.stage = "indexed"
        job.error_code = None
        job.error_detail = None
        await session.flush()

        # 6. Purge older version vectors after promotion
        if target_version > 1:
            await indexer.cleanup_old_versions(
                tenant_id=tenant_id, doc_id=doc.id, active_version=target_version
            )
    except Exception as exc:
        doc.status = "failed"
        doc.error_code = "ERR_INGESTION_FAILED"
        doc.error_message = str(exc)[:500]
        job.status = "failed"
        job.error_code = "ERR_INGESTION_FAILED"
        job.error_detail = str(exc)[:1000]
        await session.flush()
        raise
    finally:
        if owns_qdrant:
            await qdrant.close()


async def process_ingestion_job(ctx: dict, job_id: str, tenant_id: str) -> None:
    """Arq worker task for document ingestion/reindexing."""
    async with async_session_factory() as session, session.begin():
        await run_ingestion_pipeline(
            session, job_id=UUID(job_id), tenant_id=UUID(tenant_id)
        )


async def process_deletion_job(ctx: dict, doc_id: str, tenant_id: str) -> None:
    """Arq worker task to purge Qdrant vectors, object storage, and DB record."""
    tid = UUID(tenant_id)
    did = UUID(doc_id)
    qdrant = QdrantService()
    try:
        await qdrant.delete_by_doc(tenant_id=str(tid), doc_id=str(did))
        delete_document_dir(tid, did)
        async with async_session_factory() as session, session.begin():
            await set_tenant_context(session, str(tid))
            await session.execute(
                delete(Document).where(Document.id == did, Document.tenant_id == tid)
            )
    finally:
        await qdrant.close()


async def process_acl_sync_job(ctx: dict, doc_id: str, tenant_id: str) -> None:
    """Arq worker task to synchronize Qdrant payload ACL tokens."""
    tid = UUID(tenant_id)
    did = UUID(doc_id)
    qdrant = QdrantService()
    try:
        async with async_session_factory() as session, session.begin():
            await set_tenant_context(session, str(tid))
            doc = (
                await session.execute(
                    select(Document).where(Document.id == did, Document.tenant_id == tid)
                )
            ).scalar_one_or_none()
            if doc is None or doc.active_version <= 0:
                return
            acl_tokens = await _build_acl_tokens(session, tid, did)
            indexer = IndexingService(qdrant)
            await indexer.update_acl_payload(
                tenant_id=tid,
                doc_id=did,
                active_version=doc.active_version,
                acl_tokens=acl_tokens,
            )
    finally:
        await qdrant.close()
