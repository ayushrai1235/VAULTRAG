from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class UploadResponse(BaseModel):
    doc_id: UUID
    job_id: UUID
    status: str = "queued"


class PermissionGrant(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_type: Literal["role", "user"]
    subject_id: str = Field(min_length=1, max_length=128)
    permission: Literal["read", "manage"] = "read"


class PermissionUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    permissions: list[PermissionGrant]


class DocumentListItem(BaseModel):
    id: UUID
    title: str
    status: str
    active_version: int
    latest_version: int
    total_pages: int | None = None
    chunk_count: int | None = None
    access_scope: list[str]
    mime_type: str
    language: str
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class DocumentListResponse(BaseModel):
    items: list[DocumentListItem]
    total: int
    limit: int
    offset: int


class PageChunkItem(BaseModel):
    chunk_id: UUID
    chunk_index: int
    anchor_type: Literal["page", "section"]
    page_number: int | None = None
    section_heading: str | None = None
    raw_text: str
    document_version: int


class DocumentPageResponse(BaseModel):
    doc_id: UUID
    doc_title: str
    document_version: int
    page_number: int
    total_pages: int | None = None
    chunks: list[PageChunkItem]
