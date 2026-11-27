from uuid import UUID

from qdrant_client.models import (
    Condition,
    FieldCondition,
    Filter,
    MatchValue,
    PointStruct,
    Range,
    SparseVector,
)

from app.services.chunking import ChunkResult
from app.services.qdrant_client import QdrantService


class IndexVerificationError(RuntimeError):
    """Raised when Qdrant point count does not match expected indexed chunks."""


class IndexingService:
    """Handles blue-green Qdrant indexing, ACL payload sync, and version cleanup."""

    def __init__(self, qdrant: QdrantService) -> None:
        self.qdrant = qdrant

    async def index_document(
        self,
        *,
        tenant_id: UUID,
        doc_id: UUID,
        doc_title: str,
        target_version: int,
        chunks: list[ChunkResult],
        dense_vecs: list[list[float]],
        sparse_vecs: list[SparseVector],
        acl_tokens: list[str],
    ) -> int:
        """Idempotently upsert version-tagged points and verify exact Qdrant count."""
        await self.qdrant.ensure_collection()

        points: list[PointStruct] = []
        for chunk, d_vec, s_vec in zip(chunks, dense_vecs, sparse_vecs, strict=True):
            points.append(
                PointStruct(
                    id=str(chunk.chunk_id),
                    vector={"dense": d_vec, "sparse": s_vec},
                    payload={
                        "chunk_id": str(chunk.chunk_id),
                        "tenant_id": str(tenant_id),
                        "doc_id": str(doc_id),
                        "document_version": target_version,
                        "acl_tokens": acl_tokens,
                        "anchor_type": chunk.anchor_type,
                        "page_number": chunk.page_number,
                        "section_heading": chunk.section_heading,
                        "doc_title": doc_title,
                    },
                )
            )

        batch_size = 100
        for i in range(0, len(points), batch_size):
            await self.qdrant.upsert_chunks(points[i : i + batch_size])

        count_filter = Filter(
            must=[
                FieldCondition(key="tenant_id", match=MatchValue(value=str(tenant_id))),
                FieldCondition(key="doc_id", match=MatchValue(value=str(doc_id))),
                FieldCondition(
                    key="document_version", match=MatchValue(value=target_version)
                ),
            ]
        )
        res = await self.qdrant.client.count(
            collection_name=self.qdrant.collection_name,
            count_filter=count_filter,
            exact=True,
        )
        if res.count != len(chunks):
            raise IndexVerificationError(
                f"Expected {len(chunks)} points in Qdrant for doc={doc_id} v{target_version}, "
                f"found {res.count}"
            )
        return res.count

    async def update_acl_payload(
        self,
        *,
        tenant_id: UUID,
        doc_id: UUID,
        active_version: int,
        acl_tokens: list[str],
    ) -> None:
        """Sync Qdrant payload `acl_tokens` for defense-in-depth pre-filtering."""
        conditions: list[Condition] = [
            FieldCondition(key="tenant_id", match=MatchValue(value=str(tenant_id))),
            FieldCondition(key="doc_id", match=MatchValue(value=str(doc_id))),
            FieldCondition(key="document_version", match=MatchValue(value=active_version)),
        ]
        await self.qdrant.client.set_payload(
            collection_name=self.qdrant.collection_name,
            payload={"acl_tokens": acl_tokens},
            points=Filter(must=conditions),
            wait=True,
        )

    async def cleanup_old_versions(
        self, *, tenant_id: UUID, doc_id: UUID, active_version: int
    ) -> None:
        """Purge Qdrant points older than the newly promoted active_version."""
        conditions: list[Condition] = [
            FieldCondition(key="tenant_id", match=MatchValue(value=str(tenant_id))),
            FieldCondition(key="doc_id", match=MatchValue(value=str(doc_id))),
            FieldCondition(key="document_version", range=Range(lt=active_version)),
        ]
        await self.qdrant.client.delete(
            collection_name=self.qdrant.collection_name,
            points_selector=Filter(must=conditions),
            wait=True,
        )
