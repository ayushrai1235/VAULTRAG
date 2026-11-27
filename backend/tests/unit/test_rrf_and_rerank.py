from uuid import uuid4

from app.services.reranking import _deduplicate_and_cap
from app.services.retrieval import RetrievalCandidate, reciprocal_rank_fusion


def test_reciprocal_rank_fusion_orders_shared_top_hit_first() -> None:
    fused = reciprocal_rank_fusion(
        dense_ids=["d1", "d2", "d3"],
        sparse_ids=["d2", "d4", "d1"],
        k=60,
        top_n=10,
    )
    ids = [item[0] for item in fused]
    # d1 (rank 0 + rank 2) and d2 (rank 1 + rank 0) share top scores, d2 slightly ahead (1/62+1/61 vs 1/61+1/63)
    assert ids[0] == "d2"
    assert ids[1] == "d1"


def test_deduplicate_and_cap_enforces_jaccard_and_page_limit() -> None:
    doc_id = uuid4()
    c1 = RetrievalCandidate(
        chunk_id=uuid4(),
        doc_id=doc_id,
        document_version=1,
        doc_title="doc.pdf",
        anchor_type="page",
        page_number=1,
        section_heading=None,
        rrf_score=0.9,
        raw_text="Annual paid leave is twenty one days for full time employees",
    )
    c2_dup = RetrievalCandidate(
        chunk_id=uuid4(),
        doc_id=doc_id,
        document_version=1,
        doc_title="doc.pdf",
        anchor_type="page",
        page_number=1,
        section_heading=None,
        rrf_score=0.85,
        raw_text="Annual paid leave is twenty one days for full time employees",
    )
    c3 = RetrievalCandidate(
        chunk_id=uuid4(),
        doc_id=doc_id,
        document_version=1,
        doc_title="doc.pdf",
        anchor_type="page",
        page_number=1,
        section_heading=None,
        rrf_score=0.8,
        raw_text="Sick leave requires manager approval after three consecutive days",
    )
    c4_over_cap = RetrievalCandidate(
        chunk_id=uuid4(),
        doc_id=doc_id,
        document_version=1,
        doc_title="doc.pdf",
        anchor_type="page",
        page_number=1,
        section_heading=None,
        rrf_score=0.7,
        raw_text="Parental leave provides sixteen weeks of paid time off",
    )

    kept = _deduplicate_and_cap([c1, c2_dup, c3, c4_over_cap])
    assert [c.chunk_id for c in kept] == [c1.chunk_id, c3.chunk_id]
