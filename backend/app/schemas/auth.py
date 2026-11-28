from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.constants import DemoPersona


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class UserSummary(BaseModel):
    id: UUID
    email: str
    full_name: str | None = None
    status: str = "active"


class MembershipSummary(BaseModel):
    tenant_id: UUID
    tenant_name: str
    tenant_slug: str
    roles: list[str]
    is_admin: bool


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserSummary | None = None
    memberships: list[MembershipSummary]


class RefreshResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class DemoSwitchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    demo_persona_id: DemoPersona


class AuthenticatedUser(BaseModel):
    user_id: UUID
    email: str
    is_platform_operator: bool
    active_tenant_id: UUID | None = None


class RegisterCompanyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=1, max_length=255)
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    company_name: str = Field(min_length=1, max_length=120)
    company_slug: str | None = Field(default=None, max_length=64)


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=1, max_length=255)
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    invite_token: str | None = None


class AcceptInviteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=255)
    full_name: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, max_length=128)


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class AuthSessionResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserSummary
    active_tenant: MembershipSummary | None = None
    memberships: list[MembershipSummary]
