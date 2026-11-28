import asyncio
import re
from dataclasses import dataclass
from typing import Any

from sentence_transformers import CrossEncoder

from app.core.config import get_settings
from app.services.retrieval import RetrievalCandidate

_WORD_RE = re.compile(r"\w+")


@dataclass
class RankedCandidate:
    candidate: RetrievalCandidate
    rerank_score: float


def _jaccard_similarity(a: str, b: str) -> float:
    tokens_a = set(_WORD_RE.findall(a.lower()))
    tokens_b = set(_WORD_RE.findall(b.lower()))
    if not tokens_a or not tokens_b:
        return 0.0
    return len(tokens_a & tokens_b) / len(tokens_a | tokens_b)


def _deduplicate_and_cap(
    candidates: list[RetrievalCandidate],
    jaccard_cutoff: float = 0.92,
    max_per_page: int = 2,
) -> list[RetrievalCandidate]:
    selected: list[RetrievalCandidate] = []
    page_counts: dict[tuple[str, int | str | None], int] = {}

    for cand in candidates:
        page_key = (
            str(cand.doc_id),
            cand.page_number if cand.anchor_type == "page" else cand.section_heading,
        )
        if page_counts.get(page_key, 0) >= max_per_page:
            continue
        if any(
            _jaccard_similarity(cand.raw_text, kept.raw_text) > jaccard_cutoff
            for kept in selected
        ):
            continue
        selected.append(cand)
        page_counts[page_key] = page_counts.get(page_key, 0) + 1
    return selected


class RerankingService:
    """Lazy-loaded cross-encoder reranker (FastAPI process only)."""

    _model: Any = None
    _loaded_model_name: str | None = None

    @classmethod
    def _get_model(cls) -> Any:
        settings = get_settings()
        if cls._model is None or cls._loaded_model_name != settings.RERANKER_MODEL:
            cls._model = CrossEncoder(settings.RERANKER_MODEL)
            cls._loaded_model_name = settings.RERANKER_MODEL
        return cls._model

    async def rerank_and_gate(
        self,
        query: str,
        candidates: list[RetrievalCandidate],
        pipeline_mode: str = "E7",
    ) -> list[RankedCandidate]:
        """Deduplicate, score with cross-encoder (E4+), and apply calibrated gate."""
        if not candidates:
            return []

        settings = get_settings()
        deduped = _deduplicate_and_cap(candidates)
        if not deduped:
            return []

        # Modes E1–E3 bypass cross-encoder reranking
        if pipeline_mode in ("E1", "E2", "E3"):
            return [
                RankedCandidate(candidate=c, rerank_score=c.rrf_score)
                for c in deduped[: settings.GENERATION_TOP_K]
            ]

        model = self._get_model()

        def _predict_with_windows() -> list[float]:
            # Build (candidate_idx, text) pairs; add 180-word overlapping windows (stride 90)
            # for longer chunks so 512-subword cross-encoder truncation never drops tail facts.
            pair_texts: list[tuple[str, str]] = []
            pair_owner: list[int] = []
            for idx, cand in enumerate(deduped):
                pair_texts.append((query, cand.raw_text))
                pair_owner.append(idx)
                words = cand.raw_text.split()
                if len(words) > 220:
                    for start in range(0, len(words), 90):
                        win = " ".join(words[start : start + 180])
                        pair_texts.append((query, win))
                        pair_owner.append(idx)
                        if start + 180 >= len(words):
                            break

            raw_scores = model.predict(pair_texts)
            best_per_cand = [float("-inf")] * len(deduped)
            for owner_idx, raw_s in zip(pair_owner, raw_scores, strict=True):
                best_per_cand[owner_idx] = max(best_per_cand[owner_idx], float(raw_s))
            return best_per_cand

        scores = await asyncio.to_thread(_predict_with_windows)

        scored = sorted(
            [
                RankedCandidate(candidate=cand, rerank_score=score)
                for cand, score in zip(deduped, scores, strict=True)
            ],
            key=lambda item: item.rerank_score,
            reverse=True,
        )

        # Calibrated threshold gate
        passing = [item for item in scored if item.rerank_score >= settings.RERANK_THRESHOLD]
        if not passing:
            return []

        # Adaptive elbow drop-off selecting 3..GENERATION_TOP_K (up to 6) chunks
        max_k = min(settings.GENERATION_TOP_K, len(passing))
        if max_k <= 3:
            return passing[:max_k]

        top_score = passing[0].rerank_score
        selected = passing[:3]
        for item in passing[3:max_k]:
            # Keep additional multi-hop passages unless score drops sharply below top score
            if (top_score - item.rerank_score) > 7.0:
                break
            selected.append(item)
        return selected
