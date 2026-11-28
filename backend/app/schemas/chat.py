from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

ClaimStatus = Literal[
    "verified",
    "partially_supported",
    "conflicting_evidence",
    "unsupported",
    "contradicted",
    "invalid_citation",
    "insufficient_evidence",
]


class DraftClaim(BaseModel):
    text: str
    source_ids: list[str] = Field(min_length=1)
    conflicts_with_claim_index: int | None = None


class DraftAnswer(BaseModel):
    abstained: bool
    abstention_reason: str | None = None
    has_conflicting_sources: bool = False
    claims: list[DraftClaim] = Field(default_factory=list)


class VerifiedCitation(BaseModel):
    source_id: str
    doc_id: str
    doc_title: str
    document_version: int
    anchor_type: Literal["page", "section"]
    page_number: int | None = None
    section_heading: str | None = None
    chunk_id: str
    excerpt: str
    rerank_score: float


class VerifiedClaim(BaseModel):
    text: str
    status: ClaimStatus
    verifier_score: float | None = None
    citations: list[VerifiedCitation]
    conflict_group_id: str | None = None


class QueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=2000)
    conversation_id: UUID | None = None
    strict_mode: bool = True
    pipeline_mode: str | None = None


class PipelineTrace(BaseModel):
    trace_id: UUID
    rewritten_query: str | None = None
    original_query: str
    pre_filtered_candidates: int = 0
    reranked_count: int = 0
    verification_mode: str = "strict"
    pipeline_mode: str = "E7"
    authz_ms: int = 0
    rewrite_ms: int = 0
    retrieval_ms: int = 0
    rerank_ms: int = 0
    generate_ms: int = 0
    verify_ms: int = 0
    total_ms: int = 0


class VerifiedAnswer(BaseModel):
    conversation_id: UUID
    message_id: UUID
    abstained: bool
    abstention_code: str | None = None
    abstention_message: str | None = None
    has_conflicting_sources: bool = False
    claims: list[VerifiedClaim] = Field(default_factory=list)
    suppressed_claims: list[VerifiedClaim] = Field(default_factory=list)
    trace: PipelineTrace
