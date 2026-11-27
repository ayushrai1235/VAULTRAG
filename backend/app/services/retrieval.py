import asyncio
from collections import defaultdict
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from qdrant_client.models import Condition, FieldCondition, Filter, MatchAny, MatchValue

from app.core.config import get_settings
from app.services.embeddings import EmbeddingService
from app.services.qdrant_client import QdrantService


@dataclass
class RetrievalCandidate:
    chunk_id: UUID
    doc_id: UUID
    document_version: int
    doc_title: str
    anchor_type: Literal["page", "section"]
    page_number: int | None
    section_heading: str | None
    rrf_score: float
    raw_text: str = ""


def reciprocal_rank_fusion(
    dense_ids: list[str], sparse_ids: list[str], k: int = 60, top_n: int = 20
) -> list[tuple[str, float]]:
    """Compute Reciprocal Rank Fusion over dense and sparse ranked ID lists."""
    scores: dict[str, float] = defaultdict(float)
    for rank, item_id in enumerate(dense_ids):
        scores[item_id] += 1.0 / (k + rank + 1)
    for rank, item_id in enumerate(sparse_ids):
        scores[item_id] += 1.0 / (k + rank + 1)
    return sorted(scores.items(), key=lambda pair: pair[1], reverse=True)[:top_n]


class RetrievalService:
    """Pre-filtered hybrid retrieval with configurable ablation legs (E1–E8)."""

    def __init__(
        self,
        qdrant: QdrantService | None = None,
        embedder: EmbeddingService | None = None,
    ) -> None:
        self.qdrant = qdrant or QdrantService()
        self.embedder = embedder or EmbeddingService()

    async def hybrid_search(
        self,
        *,
        query: str,
        tenant_id: UUID,
        acl_tokens: list[str] | None,
        pipeline_mode: str = "E7",
        prefetch_k: int = 30,
        top_n: int | None = None,
    ) -> list[RetrievalCandidate]:
        """Run dense, sparse, or fused hybrid search respecting `pipeline_mode`."""
        settings = get_settings()
        limit = top_n or settings.RERANK_TOP_N
        conditions: list[Condition] = [
            FieldCondition(key="tenant_id", match=MatchValue(value=str(tenant_id)))
        ]
        if acl_tokens is not None:
            conditions.append(
                FieldCondition(key="acl_tokens", match=MatchAny(any=acl_tokens))
            )
        query_filter = Filter(must=conditions)

        use_dense = pipeline_mode != "E2"
        use_sparse = pipeline_mode != "E1"

        dense_task = (
            self.embedder.embed_query_dense(query) if use_dense else asyncio.sleep(0, result=None)
        )
        sparse_task = (
            self.embedder.embed_query_sparse(query) if use_sparse else asyncio.sleep(0, result=None)
        )
        dense_vec, sparse_vec = await asyncio.gather(dense_task, sparse_task)

        dense_points = []
        sparse_points = []
        search_coros = []
        if use_dense and dense_vec is not None:
            search_coros.append(
                self.qdrant.client.query_points(
                    collection_name=self.qdrant.collection_name,
                    query=dense_vec,
                    using="dense",
                    query_filter=query_filter,
                    limit=prefetch_k,
                    with_payload=True,
                )
            )
        if use_sparse and sparse_vec is not None:
            search_coros.append(
                self.qdrant.client.query_points(
                    collection_name=self.qdrant.collection_name,
                    query=sparse_vec,
                    using="sparse",
                    query_filter=query_filter,
                    limit=prefetch_k,
                    with_payload=True,
                )
            )

        responses = await asyncio.gather(*search_coros)
        idx = 0
        if use_dense and dense_vec is not None:
            dense_points = responses[idx].points
            idx += 1
        if use_sparse and sparse_vec is not None:
            sparse_points = responses[idx].points

        point_map = {str(pt.id): pt for pt in [*dense_points, *sparse_points]}
        fused = reciprocal_rank_fusion(
            [str(pt.id) for pt in dense_points],
            [str(pt.id) for pt in sparse_points],
            k=settings.RRF_K,
            top_n=limit,
        )

        candidates: list[RetrievalCandidate] = []
        for pid, score in fused:
            pt = point_map[pid]
            payload = pt.payload or {}
            anchor_type: Literal["page", "section"] = (
                "section" if payload.get("anchor_type") == "section" else "page"
            )
            candidates.append(
                RetrievalCandidate(
                    chunk_id=UUID(str(payload.get("chunk_id", pid))),
                    doc_id=UUID(str(payload["doc_id"])),
                    document_version=int(payload["document_version"]),
                    doc_title=str(payload.get("doc_title", "Untitled")),
                    anchor_type=anchor_type,
                    page_number=(
                        int(payload["page_number"])
                        if payload.get("page_number") is not None
                        else None
                    ),
                    section_heading=payload.get("section_heading"),
                    rrf_score=score,
                )
            )
        return candidates
