from uuid import UUID

from pydantic import BaseModel

from app.core.constants import DemoPersona


class LoginRequest(BaseModel):
    email: str
    password: str


class MembershipSummary(BaseModel):
    tenant_id: UUID
    tenant_name: str
    tenant_slug: str
    roles: list[str]
    is_admin: bool


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    memberships: list[MembershipSummary]


class RefreshResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class DemoSwitchRequest(BaseModel):
    demo_persona_id: DemoPersona


class AuthenticatedUser(BaseModel):
    user_id: UUID
    email: str
    is_platform_operator: bool
    active_tenant_id: UUID | None = None
