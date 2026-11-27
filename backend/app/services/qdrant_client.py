from uuid import UUID, uuid5

from qdrant_client import AsyncQdrantClient
from qdrant_client.models import (
    Condition,
    Distance,
    FieldCondition,
    Filter,
    Fusion,
    FusionQuery,
    KeywordIndexParams,
    KeywordIndexType,
    MatchAny,
    MatchValue,
    Modifier,
    PayloadSchemaType,
    PointStruct,
    Prefetch,
    ScoredPoint,
    SparseVector,
    SparseVectorParams,
    VectorParams,
)

from app.core.config import get_settings

NAMESPACE_VAULTRAG = UUID("7f3b8c1e-4b6d-4a2e-9c1f-8e7d6c5b4a3f")


def chunk_point_id(
    tenant_id: str,
    doc_id: str,
    version: int,
    page_or_section: int | str,
    chunk_idx: int,
) -> str:
    """Generate deterministic UUIDv5 point ID for idempotent Qdrant upserts."""
    return str(
        uuid5(
            NAMESPACE_VAULTRAG,
            f"{tenant_id}:{doc_id}:{version}:{page_or_section}:{chunk_idx}",
        )
    )


class QdrantService:
    """Defense-in-depth hybrid retrieval vector store wrapper."""

    def __init__(self, url: str | None = None, collection_name: str | None = None) -> None:
        settings = get_settings()
        self.url = url or settings.QDRANT_URL
        self.collection_name = collection_name or settings.QDRANT_COLLECTION
        self.dense_dim = settings.DENSE_EMBEDDING_DIM
        self.client = AsyncQdrantClient(url=self.url)

    async def close(self) -> None:
        await self.client.close()

    async def ensure_collection(self) -> None:
        """Create the hybrid collection and mandatory payload indexes if missing."""
        exists = await self.client.collection_exists(self.collection_name)
        if not exists:
            await self.client.create_collection(
                collection_name=self.collection_name,
                vectors_config={
                    "dense": VectorParams(size=self.dense_dim, distance=Distance.COSINE)
                },
                sparse_vectors_config={
                    "sparse": SparseVectorParams(modifier=Modifier.NONE)
                },
            )

        await self.client.create_payload_index(
            collection_name=self.collection_name,
            field_name="tenant_id",
            field_schema=KeywordIndexParams(type=KeywordIndexType.KEYWORD, is_tenant=True),
        )
        await self.client.create_payload_index(
            collection_name=self.collection_name,
            field_name="doc_id",
            field_schema=PayloadSchemaType.KEYWORD,
        )
        await self.client.create_payload_index(
            collection_name=self.collection_name,
            field_name="document_version",
            field_schema=PayloadSchemaType.INTEGER,
        )
        await self.client.create_payload_index(
            collection_name=self.collection_name,
            field_name="acl_tokens",
            field_schema=PayloadSchemaType.KEYWORD,
        )

    async def upsert_chunks(self, points: list[PointStruct]) -> None:
        """Idempotently upsert chunk points into Qdrant."""
        if not points:
            return
        await self.client.upsert(collection_name=self.collection_name, points=points, wait=True)

    async def delete_by_doc(
        self, tenant_id: str, doc_id: str, version: int | None = None
    ) -> None:
        """Delete points matching (tenant_id, doc_id, [document_version])."""
        conditions: list[Condition] = [
            FieldCondition(key="tenant_id", match=MatchValue(value=str(tenant_id))),
            FieldCondition(key="doc_id", match=MatchValue(value=str(doc_id))),
        ]
        if version is not None:
            conditions.append(
                FieldCondition(key="document_version", match=MatchValue(value=version))
            )
        await self.client.delete(
            collection_name=self.collection_name,
            points_selector=Filter(must=conditions),
            wait=True,
        )

    async def hybrid_search(
        self,
        tenant_id: str,
        acl_tokens: list[str] | None,
        dense_vector: list[float],
        sparse_vector: SparseVector,
        top_k: int = 30,
        limit: int = 20,
    ) -> list[ScoredPoint]:
        """Run pre-filtered dense + sparse prefetch with native RRF fusion."""
        conditions: list[Condition] = [
            FieldCondition(key="tenant_id", match=MatchValue(value=str(tenant_id)))
        ]
        if acl_tokens is not None:
            conditions.append(
                FieldCondition(key="acl_tokens", match=MatchAny(any=acl_tokens))
            )
        query_filter = Filter(must=conditions)

        response = await self.client.query_points(
            collection_name=self.collection_name,
            prefetch=[
                Prefetch(
                    query=dense_vector,
                    using="dense",
                    filter=query_filter,
                    limit=top_k,
                ),
                Prefetch(
                    query=sparse_vector,
                    using="sparse",
                    filter=query_filter,
                    limit=top_k,
                ),
            ],
            query=FusionQuery(fusion=Fusion.RRF),
            limit=limit,
            with_payload=True,
        )
        return response.points
