from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class TenantMembershipItem(BaseModel):
    tenant_id: UUID
    tenant_name: str
    tenant_slug: str
    isolation_tier: str
    roles: list[str]
    is_admin: bool


class TenantActivateResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    active_tenant: TenantMembershipItem


class CreateTenantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    slug: str | None = Field(default=None, max_length=64)


class UpdateTenantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)


class TenantDetailResponse(BaseModel):
    id: UUID
    name: str
    slug: str
    isolation_tier: str
    available_roles: list[str]
    created_at: datetime
    member_count: int
    document_count: int
    chunk_count: int


class TenantRolesResponse(BaseModel):
    tenant_id: UUID
    available_roles: list[str]


class AddRoleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str = Field(min_length=2, max_length=32)


class MemberItem(BaseModel):
    user_id: UUID
    full_name: str | None = None
    email: str
    roles: list[str]
    is_tenant_admin: bool
    status: str
    created_at: datetime


class CreateMemberRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=1, max_length=255)
    email: str = Field(min_length=3, max_length=255)
    temporary_password: str | None = Field(default=None, max_length=128)
    roles: list[str] = Field(default_factory=lambda: ["public"])
    is_tenant_admin: bool = False


class UpdateMemberRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    roles: list[str] | None = None
    is_tenant_admin: bool | None = None
    status: Literal["active", "suspended"] | None = None


class CreateInviteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=255)
    roles: list[str] = Field(default_factory=lambda: ["public"])
    is_tenant_admin: bool = False
    expires_in_days: int = Field(default=7, ge=1, le=30)


class InviteItem(BaseModel):
    id: UUID
    tenant_id: UUID
    email: str
    roles: list[str]
    is_tenant_admin: bool
    status: str
    expires_at: datetime
    created_at: datetime


class InviteCreateResponse(InviteItem):
    invite_token: str
    invite_path: str


class AuditLogItem(BaseModel):
    id: UUID
    tenant_id: UUID
    actor_user_id: UUID
    actor_email: str | None = None
    actor_name: str | None = None
    action: str
    resource_type: str
    resource_ids: list[str]
    outcome: str
    trace_id: UUID | None = None
    metadata_json: dict[str, Any] | None = None
    created_at: datetime


class AuditLogListResponse(BaseModel):
    items: list[AuditLogItem]
    total: int
    limit: int
    offset: int
