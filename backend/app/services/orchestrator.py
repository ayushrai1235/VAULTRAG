import time
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import AuthorizationService
from app.core.config import get_settings
from app.core.constants import ErrorCode
from app.core.exceptions import ForbiddenError, ResourceNotFoundError, VaultRAGError
from app.models.chunk import DocumentChunk
from app.models.conversation import Conversation
from app.models.message import Message
from app.schemas.auth import AuthenticatedUser
from app.schemas.chat import (
    PipelineTrace,
    QueryRequest,
    VerifiedAnswer,
    VerifiedClaim,
)
from app.services.audit import AuditService
from app.services.generation import GenerationService
from app.services.query_rewriter import QueryRewriter
from app.services.reranking import RerankingService
from app.services.retrieval import RetrievalCandidate, RetrievalService
from app.services.verification import DeterministicVerifier, SemanticVerifier

VALID_PIPELINE_MODES = frozenset({"E1", "E2", "E3", "E4", "E5", "E6", "E7", "E8"})
UNIFORM_ABSTENTION_MSG = (
    "No authorized sources contained sufficient evidence to answer this question."
)

StageCallback = Callable[[dict[str, Any]], Awaitable[None]]


class QueryOrchestrator:
    """Executes the full fail-closed, verifiable RAG query pipeline."""

    def __init__(
        self,
        *,
        authz: AuthorizationService | None = None,
        rewriter: QueryRewriter | None = None,
        retrieval: RetrievalService | None = None,
        reranker: RerankingService | None = None,
        generator: GenerationService | None = None,
        det_verifier: DeterministicVerifier | None = None,
        sem_verifier: SemanticVerifier | None = None,
        audit: AuditService | None = None,
    ) -> None:
        self.authz = authz or AuthorizationService()
        self.rewriter = rewriter or QueryRewriter()
        self.retrieval = retrieval or RetrievalService()
        self.reranker = reranker or RerankingService()
        self.generator = generator or GenerationService()
        self.det_verifier = det_verifier or DeterministicVerifier(self.authz)
        self.sem_verifier = sem_verifier or SemanticVerifier()
        self.audit = audit or AuditService()

    async def execute(
        self,
        *,
        request: QueryRequest,
        user: AuthenticatedUser,
        db: AsyncSession,
        on_stage: StageCallback | None = None,
    ) -> VerifiedAnswer:
        t_start = time.perf_counter()
        trace_id = uuid4()
        settings = get_settings()

        def _elapsed_ms() -> int:
            return int((time.perf_counter() - t_start) * 1000)

        # 1. Fail-closed authorization & pipeline_mode gate
        if user.active_tenant_id is None:
            raise ForbiddenError("No active tenant selected")
        tenant_id = user.active_tenant_id

        t_authz = time.perf_counter()
        membership = await self.authz.resolve_membership(db, user.user_id, tenant_id)

        pipeline_mode = settings.PIPELINE_MODE
        if request.pipeline_mode is not None:
            if settings.APP_ENV == "production":
                raise ForbiddenError("pipeline_mode override is disabled in production")
            if not membership.is_tenant_admin:
                raise ForbiddenError("pipeline_mode override requires tenant admin")
            if request.pipeline_mode not in VALID_PIPELINE_MODES:
                raise VaultRAGError(
                    detail=f"Invalid pipeline_mode '{request.pipeline_mode}'",
                    status_code=400,
                )
            pipeline_mode = request.pipeline_mode

        # Validate or prepare conversation ownership before retrieval
        conv: Conversation | None = None
        if request.conversation_id is not None:
            conv = (
                await db.execute(
                    select(Conversation).where(
                        Conversation.id == request.conversation_id,
                        Conversation.tenant_id == tenant_id,
                        Conversation.user_id == user.user_id,
                    )
                )
            ).scalar_one_or_none()
            if conv is None:
                raise ResourceNotFoundError()

        acl_tokens = (
            None
            if membership.is_tenant_admin
            else self.authz.compute_acl_tokens(membership)
        )
        authz_ms = int((time.perf_counter() - t_authz) * 1000)

        if on_stage is not None:
            await on_stage({"stage": "authorizing", "elapsed_ms": _elapsed_ms()})

        # 2. Multi-turn standalone query reformulation
        t_rewrite = time.perf_counter()
        search_query, original_if_rewritten = await self.rewriter.rewrite(
            request.query, request.conversation_id, tenant_id, db
        )
        rewrite_ms = int((time.perf_counter() - t_rewrite) * 1000)

        if on_stage is not None:
            await on_stage(
                {
                    "stage": "retrieving",
                    "rewritten_query": search_query if original_if_rewritten else None,
                    "elapsed_ms": _elapsed_ms(),
                }
            )

        # 3. Pre-filtered Hybrid Search + Mandatory Live PG ACL Recheck
        t_ret = time.perf_counter()
        candidates = await self.retrieval.hybrid_search(
            query=search_query,
            tenant_id=tenant_id,
            acl_tokens=acl_tokens,
            pipeline_mode=pipeline_mode,
        )

        # Always run authoritative PG recheck regardless of pipeline_mode
        pairs = [(c.chunk_id, c.doc_id, c.document_version) for c in candidates]
        allowed_chunk_ids = await self.authz.batch_filter_chunks(
            db, user.user_id, tenant_id, pairs
        )
        authorized_candidates: list[RetrievalCandidate] = [
            c for c in candidates if c.chunk_id in allowed_chunk_ids
        ]

        # Hydrate authoritative raw_text from PostgreSQL document_chunks
        if authorized_candidates:
            chunk_rows = (
                await db.execute(
                    select(DocumentChunk).where(
                        DocumentChunk.tenant_id == tenant_id,
                        DocumentChunk.id.in_([c.chunk_id for c in authorized_candidates]),
                    )
                )
            ).scalars().all()
            raw_map = {row.id: row.raw_text for row in chunk_rows}
            for cand in authorized_candidates:
                cand.raw_text = raw_map.get(cand.chunk_id, "")
            authorized_candidates = [c for c in authorized_candidates if c.raw_text]

        retrieval_ms = int((time.perf_counter() - t_ret) * 1000)

        if on_stage is not None:
            await on_stage(
                {
                    "stage": "reranking",
                    "candidates": len(authorized_candidates),
                    "elapsed_ms": _elapsed_ms(),
                }
            )

        # 4. Reranking & Calibrated Threshold Gate
        t_rerank = time.perf_counter()
        selected = await self.reranker.rerank_and_gate(
            search_query, authorized_candidates, pipeline_mode=pipeline_mode
        )
        rerank_ms = int((time.perf_counter() - t_rerank) * 1000)

        generate_ms = 0
        verify_ms = 0
        abstained = False
        abstention_code: str | None = None
        abstention_message: str | None = None
        has_conflicting_sources = False
        kept_claims: list[VerifiedClaim] = []
        suppressed_claims: list[VerifiedClaim] = []

        if not selected:
            abstained = True
            abstention_code = ErrorCode.INSUFFICIENT_EVIDENCE.value
            abstention_message = UNIFORM_ABSTENTION_MSG
        else:
            if on_stage is not None:
                await on_stage({"stage": "verifying", "elapsed_ms": _elapsed_ms()})

            evidence_map = {f"S{idx + 1}": item for idx, item in enumerate(selected)}

            # 5. Structured Generation
            t_gen = time.perf_counter()
            draft = await self.generator.generate(
                query=search_query,
                evidence_map=evidence_map,
                conversation_context=search_query if original_if_rewritten else None,
                pipeline_mode=pipeline_mode,
            )
            generate_ms = int((time.perf_counter() - t_gen) * 1000)

            # 6. Two-Stage Verification
            t_ver = time.perf_counter()
            stage_a = await self.det_verifier.verify_stage_a(
                draft=draft,
                evidence_map=evidence_map,
                db=db,
                user_id=user.user_id,
                tenant_id=tenant_id,
                pipeline_mode=pipeline_mode,
            )
            kept_claims, suppressed_claims = await self.sem_verifier.verify_stage_b(
                query=search_query,
                claims=stage_a,
                has_conflicting_sources=draft.has_conflicting_sources,
                strict_mode=request.strict_mode,
                pipeline_mode=pipeline_mode,
            )
            verify_ms = int((time.perf_counter() - t_ver) * 1000)
            has_conflicting_sources = any(
                c.status == "conflicting_evidence" for c in kept_claims
            )

            if draft.abstained or (request.strict_mode and len(kept_claims) == 0):
                abstained = True
                abstention_code = (
                    ErrorCode.INSUFFICIENT_EVIDENCE.value
                    if draft.abstained
                    else ErrorCode.VERIFICATION_FAILED.value
                )
                abstention_message = UNIFORM_ABSTENTION_MSG

        total_ms = _elapsed_ms()
        trace = PipelineTrace(
            trace_id=trace_id,
            rewritten_query=search_query if original_if_rewritten else None,
            original_query=request.query,
            pre_filtered_candidates=len(authorized_candidates),
            reranked_count=len(selected),
            verification_mode="strict" if request.strict_mode else "diagnostic",
            pipeline_mode=pipeline_mode,
            authz_ms=authz_ms,
            rewrite_ms=rewrite_ms,
            retrieval_ms=retrieval_ms,
            rerank_ms=rerank_ms,
            generate_ms=generate_ms,
            verify_ms=verify_ms,
            total_ms=total_ms,
        )

        # Persist conversation + user/assistant messages + audit log
        if conv is None:
            conv = Conversation(
                tenant_id=tenant_id,
                user_id=user.user_id,
                title=request.query.strip()[:120] or "New Conversation",
            )
            db.add(conv)
            await db.flush()

        user_msg = Message(
            conversation_id=conv.id,
            tenant_id=tenant_id,
            role="user",
            content_json={"query": request.query},
            trace_id=trace_id,
        )
        db.add(user_msg)

        assistant_msg_id = uuid4()
        answer = VerifiedAnswer(
            conversation_id=conv.id,
            message_id=assistant_msg_id,
            abstained=abstained,
            abstention_code=abstention_code,
            abstention_message=abstention_message,
            has_conflicting_sources=has_conflicting_sources,
            claims=kept_claims,
            suppressed_claims=suppressed_claims,
            trace=trace,
        )
        db.add(
            Message(
                id=assistant_msg_id,
                conversation_id=conv.id,
                tenant_id=tenant_id,
                role="assistant",
                content_json=answer.model_dump(mode="json"),
                trace_id=trace_id,
            )
        )

        accessed_doc_ids = sorted({str(item.candidate.doc_id) for item in selected})
        await self.audit.log(
            db,
            tenant_id=tenant_id,
            actor_user_id=user.user_id,
            action="query",
            resource_type="document",
            resource_ids=accessed_doc_ids,
            outcome="allow",
            trace_id=trace_id,
            metadata={
                "pipeline_mode": pipeline_mode,
                "retrieved_count": len(authorized_candidates),
                "reranked_count": len(selected),
                "abstained": abstained,
                "total_ms": total_ms,
            },
        )
        await db.commit()
        return answer
