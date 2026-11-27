from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel


class ConversationItem(BaseModel):
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class MessageItem(BaseModel):
    id: UUID
    conversation_id: UUID
    role: str
    content_json: dict[str, Any]
    trace_id: UUID
    created_at: datetime


class ConversationDetailResponse(BaseModel):
    conversation: ConversationItem
    messages: list[MessageItem]
