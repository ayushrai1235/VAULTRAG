from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.authorization import AuthorizationService
from app.core.database import get_db
from app.core.exceptions import ForbiddenError, ResourceNotFoundError
from app.models.conversation import Conversation
from app.models.message import Message
from app.schemas.auth import AuthenticatedUser
from app.schemas.conversation import (
    ConversationDetailResponse,
    ConversationItem,
    MessageItem,
)

router = APIRouter(prefix="/conversations", tags=["conversations"])
_authz = AuthorizationService()


def _require_tenant_id(user: AuthenticatedUser) -> UUID:
    if user.active_tenant_id is None:
        raise ForbiddenError("No active tenant selected")
    return user.active_tenant_id


@router.get("", response_model=list[ConversationItem])
async def list_conversations(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ConversationItem]:
    """List conversations strictly scoped to (active_tenant_id, user_id)."""
    tenant_id = _require_tenant_id(user)
    await _authz.resolve_membership(db, user.user_id, tenant_id)

    rows = (
        await db.execute(
            select(Conversation)
            .where(
                Conversation.tenant_id == tenant_id,
                Conversation.user_id == user.user_id,
            )
            .order_by(Conversation.updated_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()
    return [
        ConversationItem(
            id=c.id,
            title=c.title,
            created_at=c.created_at,
            updated_at=c.updated_at,
        )
        for c in rows
    ]


@router.get("/{conversation_id}", response_model=ConversationDetailResponse)
async def get_conversation(
    conversation_id: UUID,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConversationDetailResponse:
    tenant_id = _require_tenant_id(user)
    await _authz.resolve_membership(db, user.user_id, tenant_id)

    conv = (
        await db.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.tenant_id == tenant_id,
                Conversation.user_id == user.user_id,
            )
        )
    ).scalar_one_or_none()
    if conv is None:
        raise ResourceNotFoundError()

    msgs = (
        await db.execute(
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.tenant_id == tenant_id,
            )
            .order_by(Message.created_at.asc())
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()

    return ConversationDetailResponse(
        conversation=ConversationItem(
            id=conv.id,
            title=conv.title,
            created_at=conv.created_at,
            updated_at=conv.updated_at,
        ),
        messages=[
            MessageItem(
                id=m.id,
                conversation_id=m.conversation_id,
                role=m.role,
                content_json=m.content_json,
                trace_id=m.trace_id,
                created_at=m.created_at,
            )
            for m in msgs
        ],
    )


@router.get("/{conversation_id}/messages", response_model=list[MessageItem])
async def get_conversation_messages(
    conversation_id: UUID,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[MessageItem]:
    detail = await get_conversation(
        conversation_id=conversation_id, limit=limit, offset=offset, user=user, db=db
    )
    return detail.messages
