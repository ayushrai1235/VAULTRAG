from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class JobItem(BaseModel):
    id: UUID
    tenant_id: UUID
    document_id: UUID
    target_version: int
    job_type: str
    status: str
    stage: str
    attempts: int
    error_code: str | None = None
    error_detail: str | None = None
    created_at: datetime
    updated_at: datetime


class JobListResponse(BaseModel):
    items: list[JobItem]
    total: int
