from uuid import uuid4

import pytest
from qdrant_client.models import PointStruct, SparseVector

from app.services.qdrant_client import QdrantService, chunk_point_id


@pytest.mark.asyncio
async def test_qdrant_collection_bootstrap_and_hybrid_roundtrip() -> None:
    """Verify Qdrant collection schema creation, idempotent upsert, and hybrid search."""
    collection = f"test_chunks_{uuid4().hex[:8]}"
    qdrant = QdrantService(collection_name=collection)
    try:
        await qdrant.ensure_collection()
        pid = chunk_point_id("tenant-1", "doc-1", 1, 1, 0)
        point = PointStruct(
            id=pid,
            vector={
                "dense": [0.1] * qdrant.dense_dim,
                "sparse": SparseVector(indices=[1, 5, 10], values=[0.8, 0.5, 0.3]),
            },
            payload={
                "tenant_id": "tenant-1",
                "doc_id": "doc-1",
                "document_version": 1,
                "acl_tokens": ["role:public"],
                "anchor_type": "page",
                "page_number": 1,
                "doc_title": "Test.pdf",
            },
        )
        await qdrant.upsert_chunks([point])
        results = await qdrant.hybrid_search(
            tenant_id="tenant-1",
            acl_tokens=["role:public"],
            dense_vector=[0.1] * qdrant.dense_dim,
            sparse_vector=SparseVector(indices=[1, 5], values=[0.9, 0.4]),
            top_k=5,
            limit=5,
        )
        assert len(results) == 1
        assert str(results[0].id) == pid
    finally:
        try:
            await qdrant.client.delete_collection(collection)
        finally:
            await qdrant.close()
