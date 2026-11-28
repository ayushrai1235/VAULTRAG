import asyncio
import json
from collections.abc import AsyncGenerator
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.exceptions import VaultRAGError
from app.core.rate_limit import enforce_rate_limit
from app.schemas.auth import AuthenticatedUser
from app.schemas.chat import QueryRequest
from app.services.orchestrator import QueryOrchestrator

router = APIRouter(prefix="/chat", tags=["chat"])


def get_orchestrator() -> QueryOrchestrator:
    """FastAPI dependency returning a QueryOrchestrator instance."""
    return QueryOrchestrator()


def _format_sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post("/query")
async def chat_query(
    body: QueryRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    orchestrator: QueryOrchestrator = Depends(get_orchestrator),
) -> Response:
    """Execute verifiable RAG query returning SSE stream (or JSON if requested)."""
    await enforce_rate_limit(
        scope="chat_query",
        identifier=str(user.user_id),
        max_requests=30,
        window_seconds=60,
        detail="Query rate limit exceeded. Please wait before sending more questions.",
    )
    accept = (request.headers.get("accept") or "").lower()
    wants_json = "application/json" in accept and "text/event-stream" not in accept

    if wants_json:
        answer = await orchestrator.execute(request=body, user=user, db=db)
        return JSONResponse(content=answer.model_dump(mode="json"))

    queue: asyncio.Queue[str | None] = asyncio.Queue()

    async def _on_stage(payload: dict[str, Any]) -> None:
        await queue.put(_format_sse("stage", payload))

    async def _run() -> None:
        try:
            answer = await orchestrator.execute(
                request=body, user=user, db=db, on_stage=_on_stage
            )
            await queue.put(_format_sse("final", answer.model_dump(mode="json")))
        except VaultRAGError as exc:
            err_payload: dict[str, Any] = {
                "detail": exc.detail,
                "status_code": exc.status_code,
            }
            if exc.code:
                err_payload["code"] = exc.code
            await queue.put(_format_sse("error", err_payload))
        finally:
            await queue.put(None)

    async def _event_stream() -> AsyncGenerator[str, None]:
        task = asyncio.create_task(_run())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
