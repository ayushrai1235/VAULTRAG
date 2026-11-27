import hashlib
from uuid import UUID, uuid4

import pymupdf
from qdrant_client.models import SparseVector

from app.core.database import set_tenant_context
from app.core.security import hash_password
from app.models.document import Document
from app.models.membership import TenantMembership
from app.models.permission import DocumentPermission
from app.models.tenant import Tenant
from app.models.user import User
from app.services.qdrant_client import QdrantService


def make_pdf_bytes(pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def deterministic_hash_dense(text: str, dim: int = 384) -> list[float]:
    """Deterministic unit vector from token hashes for fast offline integration tests."""
    vec = [0.0] * dim
    for tok in text.lower().split():
        h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
        vec[h % dim] += 1.0
    norm = sum(x * x for x in vec) ** 0.5 or 1.0
    return [x / norm for x in vec]


def deterministic_hash_sparse(text: str) -> SparseVector:
    counts: dict[int, float] = {}
    for tok in text.lower().split():
        idx = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16) % 10000
        counts[idx] = counts.get(idx, 0.0) + 1.0
    items = sorted(counts.items())
    return SparseVector(
        indices=[i for i, _ in items],
        values=[v for _, v in items],
    )


class FakeEmbeddingService:
    """Fast deterministic embedder used for deterministic pipeline integration tests."""

    async def embed_dense(self, texts: list[str]) -> list[list[float]]:
        return [deterministic_hash_dense(t) for t in texts]

    async def embed_sparse(self, texts: list[str]) -> list[SparseVector]:
        return [deterministic_hash_sparse(t) for t in texts]

    async def embed_query_dense(self, query: str) -> list[float]:
        return deterministic_hash_dense(query)

    async def embed_query_sparse(self, query: str) -> SparseVector:
        return deterministic_hash_sparse(query)


class FakeRerankingService:
    """Deterministic keyword-overlap reranker for fast pipeline integration tests."""

    def __init__(self, min_score: float = 0.0) -> None:
        self.min_score = min_score

    async def rerank_and_gate(self, query: str, candidates, pipeline_mode: str = "E7"):
        from app.services.reranking import RankedCandidate, _deduplicate_and_cap

        if not candidates:
            return []
        deduped = _deduplicate_and_cap(candidates)
        if pipeline_mode in ("E1", "E2", "E3"):
            return [RankedCandidate(candidate=c, rerank_score=c.rrf_score) for c in deduped[:6]]

        q_words = {w.strip("?.,!").lower() for w in query.split() if len(w) > 2}
        scored = []
        for c in deduped:
            c_words = {w.strip("?.,!").lower() for w in c.raw_text.split()}
            overlap = len(q_words & c_words) / max(1, len(q_words))
            if overlap >= self.min_score:
                scored.append(RankedCandidate(candidate=c, rerank_score=overlap))
        scored.sort(key=lambda x: x.rerank_score, reverse=True)
        return scored[:6]


class FakeSemanticVerifier:
    """Deterministic lexical-entailment verifier for fast pipeline integration tests."""

    async def verify_stage_b(
        self,
        *,
        query: str,
        claims,
        has_conflicting_sources: bool = False,
        strict_mode: bool = True,
        pipeline_mode: str = "E7",
    ):
        from app.schemas.chat import VerifiedClaim

        if not claims:
            return [], []
        if pipeline_mode in ("E1", "E2", "E3", "E4", "E5"):
            kept = [
                VerifiedClaim(
                    text=c.text,
                    status="invalid_citation" if c.invalid_citation else "verified",
                    verifier_score=None,
                    citations=c.citations,
                )
                for c in claims
            ]
            return ([x for x in kept if x.status != "invalid_citation"], [x for x in kept if x.status == "invalid_citation"]) if strict_mode else (kept, [])

        group_id = f"conflict-{uuid4().hex[:6]}" if has_conflicting_sources else None
        evaluated = []
        for c in claims:
            if c.invalid_citation or not c.citations:
                evaluated.append(
                    VerifiedClaim(text=c.text, status="invalid_citation", verifier_score=0.0, citations=[])
                )
                continue
            status = "conflicting_evidence" if (has_conflicting_sources and c.conflicts_with_claim_index is not None) else "verified"
            evaluated.append(
                VerifiedClaim(
                    text=c.text,
                    status=status,
                    verifier_score=0.95,
                    citations=c.citations,
                    conflict_group_id=group_id if status == "conflicting_evidence" else None,
                )
            )
        return evaluated, []


async def seed_tenant_and_users(admin_factory) -> dict[str, UUID]:
    t_id = uuid4()
    admin_id = uuid4()
    hr_id = uuid4()
    public_id = uuid4()

    async with admin_factory() as session, session.begin():
        session.add(Tenant(id=t_id, name="Test Org", slug=f"org-{t_id.hex[:8]}"))
        session.add_all(
            [
                User(id=admin_id, email=f"admin-{t_id.hex[:6]}@test.local", password_hash=hash_password("Pass123!")),
                User(id=hr_id, email=f"hr-{t_id.hex[:6]}@test.local", password_hash=hash_password("Pass123!")),
                User(id=public_id, email=f"pub-{t_id.hex[:6]}@test.local", password_hash=hash_password("Pass123!")),
            ]
        )
        await session.flush()
        session.add_all(
            [
                TenantMembership(tenant_id=t_id, user_id=admin_id, roles=["admin", "public"], is_tenant_admin=True, status="active"),
                TenantMembership(tenant_id=t_id, user_id=hr_id, roles=["hr", "public"], is_tenant_admin=False, status="active"),
                TenantMembership(tenant_id=t_id, user_id=public_id, roles=["public"], is_tenant_admin=False, status="active"),
            ]
        )
    return {"tenant_id": t_id, "admin_id": admin_id, "hr_id": hr_id, "public_id": public_id}


async def seed_indexed_doc(
    admin_factory,
    qdrant: QdrantService,
    *,
    tenant_id: UUID,
    owner_id: UUID,
    title: str,
    pages: list[str],
    roles: list[str],
    version: int = 1,
) -> UUID:
    from app.models.chunk import DocumentChunk
    from app.services.chunking import chunk_document
    from app.services.indexing import IndexingService
    from app.services.parsing import PageContent

    doc_id = uuid4()
    page_objs = [
        PageContent(anchor_type="page", page_number=i + 1, section_heading=None, text=txt)
        for i, txt in enumerate(pages)
    ]
    chunks = chunk_document(
        tenant_id=tenant_id,
        doc_id=doc_id,
        document_version=version,
        doc_title=title,
        pages=page_objs,
    )
    embedder = FakeEmbeddingService()
    dense = await embedder.embed_dense([c.contextualized_text for c in chunks])
    sparse = await embedder.embed_sparse([c.contextualized_text for c in chunks])

    async with admin_factory() as session, session.begin():
        await set_tenant_context(session, str(tenant_id))
        session.add(
            Document(
                id=doc_id,
                tenant_id=tenant_id,
                owner_id=owner_id,
                title=title,
                mime_type="application/pdf",
                storage_path=f"/tmp/{doc_id}.pdf",
                content_hash=hashlib.sha256(f"{title}-{doc_id}".encode()).hexdigest(),
                status="indexed",
                active_version=version,
                latest_version=version,
                total_pages=len(pages),
                chunk_count=len(chunks),
            )
        )
        await session.flush()
        for r in roles:
            session.add(
                DocumentPermission(
                    tenant_id=tenant_id,
                    document_id=doc_id,
                    subject_type="role",
                    subject_id=r,
                    permission="read",
                )
            )
        for ch in chunks:
            session.add(
                DocumentChunk(
                    id=ch.chunk_id,
                    tenant_id=tenant_id,
                    document_id=doc_id,
                    document_version=version,
                    anchor_type=ch.anchor_type,
                    page_number=ch.page_number,
                    section_heading=ch.section_heading,
                    chunk_index=ch.chunk_index,
                    raw_text=ch.raw_text,
                    contextualized_text=ch.contextualized_text,
                    token_count=ch.token_count,
                )
            )

    indexer = IndexingService(qdrant)
    await indexer.index_document(
        tenant_id=tenant_id,
        doc_id=doc_id,
        doc_title=title,
        target_version=version,
        chunks=chunks,
        dense_vecs=dense,
        sparse_vecs=sparse,
        acl_tokens=[f"role:{r}" for r in roles],
    )
    return doc_id
