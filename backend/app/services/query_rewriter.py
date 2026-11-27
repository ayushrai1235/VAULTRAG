import asyncio
from uuid import UUID

from google import genai
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.message import Message


class QueryRewriter:
    """Multi-turn standalone query reformulator.

    Security invariant: uses ONLY prior USER turns (k <= 4), NEVER prior
    assistant answers as authoritative factual evidence.
    """

    async def rewrite(
        self,
        current_query: str,
        conversation_id: UUID | None,
        tenant_id: UUID,
        db: AsyncSession,
    ) -> tuple[str, str | None]:
        """Return (search_query, original_query_if_rewritten)."""
        if conversation_id is None:
            return current_query, None

        stmt = (
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.tenant_id == tenant_id,
                Message.role == "user",
            )
            .order_by(Message.created_at.desc())
            .limit(4)
        )
        prior_msgs = list((await db.execute(stmt)).scalars().all())
        if not prior_msgs:
            return current_query, None

        prior_questions = [
            str(m.content_json.get("query", "")).strip()
            for m in reversed(prior_msgs)
            if m.content_json.get("query")
        ]
        if not prior_questions:
            return current_query, None

        settings = get_settings()
        if not settings.GEMINI_API_KEY:
            # Deterministic offline fallback when no external LLM key is configured
            combined = f"{prior_questions[-1]} — {current_query}"
            return combined, current_query

        history_block = "\n".join(f"- {q}" for q in prior_questions)
        prompt = (
            "Rewrite the follow-up user question into a concise, standalone search query "
            "using ONLY the prior user questions for pronoun/ellipsis resolution. "
            "Do not answer the question. Return ONLY the rewritten query text.\n\n"
            f"Prior user questions:\n{history_block}\n\n"
            f"Follow-up question: {current_query}"
        )

        def _call_llm() -> str:
            client = genai.Client(api_key=settings.GEMINI_API_KEY)
            resp = client.models.generate_content(
                model=settings.GENERATION_MODEL,
                contents=prompt,
            )
            text = (resp.text or "").strip()
            return text or current_query

        rewritten = await asyncio.to_thread(_call_llm)
        return rewritten, current_query
