import asyncio
import math
import re
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import AuthorizationService
from app.core.config import get_settings
from app.core.sanitizer import sanitize_llm_output
from app.models.chunk import DocumentChunk
from app.models.document import Document
from app.schemas.chat import (
    ClaimStatus,
    DraftAnswer,
    VerifiedCitation,
    VerifiedClaim,
)
from app.services.reranking import RankedCandidate


@dataclass
class PartiallyVerifiedClaim:
    text: str
    citations: list[VerifiedCitation]
    invalid_citation: bool = False
    conflicts_with_claim_index: int | None = None


def _softmax(logits: list[float]) -> list[float]:
    max_val = max(logits)
    exps = [math.exp(v - max_val) for v in logits]
    total = sum(exps)
    return [e / total for e in exps]


class DeterministicVerifier:
    """Stage A: Validates source_ids, maps authoritative PG metadata, and sanitizes text."""

    def __init__(self, authz: AuthorizationService | None = None) -> None:
        self.authz = authz or AuthorizationService()

    async def verify_stage_a(
        self,
        *,
        draft: DraftAnswer,
        evidence_map: dict[str, RankedCandidate],
        db: AsyncSession,
        user_id: UUID,
        tenant_id: UUID,
        pipeline_mode: str = "E7",
    ) -> list[PartiallyVerifiedClaim]:
        if draft.abstained or not draft.claims:
            return []

        # Modes E1–E4 bypass deterministic citation verification but still sanitize output
        if pipeline_mode in ("E1", "E2", "E3", "E4"):
            return [
                PartiallyVerifiedClaim(
                    text=sanitize_llm_output(c.text),
                    citations=[],
                    invalid_citation=False,
                    conflicts_with_claim_index=c.conflicts_with_claim_index,
                )
                for c in draft.claims
            ]

        # Collect all valid source_ids referenced across claims and verify live in PG
        referenced_chunk_pairs: list[tuple[UUID, UUID, int]] = []
        for claim in draft.claims:
            for sid in claim.source_ids:
                ranked = evidence_map.get(sid)
                if ranked is not None:
                    cand = ranked.candidate
                    referenced_chunk_pairs.append(
                        (cand.chunk_id, cand.doc_id, cand.document_version)
                    )

        allowed_chunk_ids = await self.authz.batch_filter_chunks(
            db, user_id, tenant_id, referenced_chunk_pairs
        )

        # Fetch authoritative metadata + raw_text from PostgreSQL document_chunks
        chunk_rows: dict[UUID, tuple[DocumentChunk, str]] = {}
        if allowed_chunk_ids:
            stmt = (
                select(DocumentChunk, Document.title)
                .join(Document, Document.id == DocumentChunk.document_id)
                .where(
                    DocumentChunk.tenant_id == tenant_id,
                    DocumentChunk.id.in_(list(allowed_chunk_ids)),
                )
            )
            for chunk_obj, doc_title in (await db.execute(stmt)).all():
                chunk_rows[chunk_obj.id] = (chunk_obj, doc_title)

        results: list[PartiallyVerifiedClaim] = []
        for claim in draft.claims:
            sanitized_text = sanitize_llm_output(claim.text)
            citations: list[VerifiedCitation] = []
            for sid in claim.source_ids:
                ranked = evidence_map.get(sid)
                if ranked is None:
                    continue
                cand = ranked.candidate
                if cand.chunk_id not in chunk_rows:
                    continue
                chunk_obj, auth_doc_title = chunk_rows[cand.chunk_id]
                anchor_type: Literal["page", "section"] = (
                    "section" if chunk_obj.anchor_type == "section" else "page"
                )
                citations.append(
                    VerifiedCitation(
                        source_id=sid,
                        doc_id=str(chunk_obj.document_id),
                        doc_title=auth_doc_title,
                        document_version=chunk_obj.document_version,
                        anchor_type=anchor_type,
                        page_number=chunk_obj.page_number,
                        section_heading=chunk_obj.section_heading,
                        chunk_id=str(chunk_obj.id),
                        excerpt=chunk_obj.raw_text,
                        rerank_score=ranked.rerank_score,
                    )
                )

            results.append(
                PartiallyVerifiedClaim(
                    text=sanitized_text,
                    citations=citations,
                    invalid_citation=(len(citations) == 0),
                    conflicts_with_claim_index=claim.conflicts_with_claim_index,
                )
            )
        return results


class SemanticVerifier:
    """Stage B: Lazy-loaded semantic support verifier (FastAPI process only)."""

    _model: Any = None
    _loaded_model_name: str | None = None

    @classmethod
    def _get_model(cls) -> Any:
        from sentence_transformers import CrossEncoder

        settings = get_settings()
        if cls._model is None or cls._loaded_model_name != settings.VERIFIER_MODEL:
            cls._model = CrossEncoder(settings.VERIFIER_MODEL)
            cls._loaded_model_name = settings.VERIFIER_MODEL
        return cls._model

    def _score_pair_sync(self, evidence_text: str, claim_text: str) -> tuple[float, float]:
        """Return (entailment_score, contradiction_score) in [0, 1].

        Normalizes PDF line breaks and scores sentence-aligned multi-sentence
        windows (1, 2, and 4 sentences) plus 140-word fallback windows so NLI
        models trained on shorter premises neither truncate nor split sentences.
        """
        model = self._get_model()
        normalized = re.sub(r"\s+", " ", evidence_text).strip()
        words = normalized.split()
        candidates: list[str] = []
        seen: set[str] = set()

        def _add_candidate(text: str) -> None:
            cleaned = text.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                candidates.append(cleaned)

        if len(words) <= 260:
            _add_candidate(normalized)

        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", normalized) if len(s.split()) >= 4]
        for size in (1, 2, 4):
            if len(sentences) >= size:
                for idx in range(len(sentences) - size + 1):
                    window_text = " ".join(sentences[idx : idx + size])
                    if len(window_text.split()) <= 260:
                        _add_candidate(window_text)

        if len(words) > 120:
            for start in range(0, len(words), 70):
                _add_candidate(" ".join(words[start : start + 140]))
                if start + 140 >= len(words):
                    break

        if not candidates:
            candidates.append(normalized or evidence_text)

        pairs = [(candidate, claim_text) for candidate in candidates]
        raw_batch = model.predict(pairs)
        id2label = getattr(getattr(model, "model", None), "config", None)
        label_map: dict[int, str] = getattr(id2label, "id2label", {}) if id2label else {}
        entail_idx = 1
        contra_idx = 0
        for idx, name in label_map.items():
            lowered = str(name).lower()
            if "entail" in lowered:
                entail_idx = int(idx)
            elif "contradict" in lowered:
                contra_idx = int(idx)

        best_entail = 0.0
        best_contra = 0.0
        for row in raw_batch:
            logits = row.tolist() if hasattr(row, "tolist") else list(row)
            if len(logits) == 1:
                prob = 1.0 / (1.0 + math.exp(-float(logits[0])))
                entail, contra = prob, 1.0 - prob
            else:
                probs = _softmax([float(x) for x in logits])
                entail, contra = probs[entail_idx], probs[contra_idx]
            best_entail = max(best_entail, entail)
            best_contra = max(best_contra, contra)
        return best_entail, best_contra

    async def verify_stage_b(
        self,
        *,
        query: str,
        claims: list[PartiallyVerifiedClaim],
        has_conflicting_sources: bool = False,
        strict_mode: bool = True,
        pipeline_mode: str = "E7",
    ) -> tuple[list[VerifiedClaim], list[VerifiedClaim]]:
        """Evaluate claim-to-evidence support and apply Strict Mode filtering.

        Returns (kept_claims, suppressed_claims).
        """
        if not claims:
            return [], []

        # Modes E1–E5 bypass semantic support verification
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
            if strict_mode:
                valid = [c for c in kept if c.status != "invalid_citation"]
                suppressed = [c for c in kept if c.status == "invalid_citation"]
                return valid, suppressed
            return kept, []

        evaluated: list[VerifiedClaim] = []
        for c in claims:
            if c.invalid_citation or not c.citations:
                evaluated.append(
                    VerifiedClaim(
                        text=c.text,
                        status="invalid_citation",
                        verifier_score=0.0,
                        citations=[],
                    )
                )
                continue

            # Evaluate individual cited excerpts and bounded combined window
            scores: list[tuple[float, float]] = []
            for cit in c.citations:
                scores.append(
                    await asyncio.to_thread(self._score_pair_sync, cit.excerpt, c.text)
                )
            if len(c.citations) > 1:
                combined = "\n".join(cit.excerpt for cit in c.citations)[:3000]
                scores.append(
                    await asyncio.to_thread(self._score_pair_sync, combined, c.text)
                )

            best_entail = max(s[0] for s in scores)
            worst_contra = max(s[1] for s in scores)

            status: ClaimStatus
            if worst_contra > 0.7 and worst_contra > best_entail:
                status = "contradicted"
            elif best_entail > 0.8:
                status = "verified"
            elif best_entail > 0.5:
                status = "partially_supported"
            else:
                status = "unsupported"

            evaluated.append(
                VerifiedClaim(
                    text=c.text,
                    status=status,
                    verifier_score=round(best_entail, 4),
                    citations=c.citations,
                )
            )

        # Conflict grouping when authorized sources contain contradictory facts
        if has_conflicting_sources:
            group_id = f"conflict-{uuid4().hex[:8]}"
            for idx, item in enumerate(evaluated):
                src_claim = claims[idx]
                if (
                    item.status in ("verified", "partially_supported")
                    and src_claim.conflicts_with_claim_index is not None
                ):
                    item.status = "conflicting_evidence"
                    item.conflict_group_id = group_id

        if not strict_mode:
            return evaluated, []

        kept_claims: list[VerifiedClaim] = []
        suppressed_claims: list[VerifiedClaim] = []
        for item in evaluated:
            if item.status in ("unsupported", "contradicted", "invalid_citation"):
                suppressed_claims.append(item)
            else:
                kept_claims.append(item)
        return kept_claims, suppressed_claims
