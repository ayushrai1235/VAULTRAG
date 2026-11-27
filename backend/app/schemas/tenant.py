from uuid import UUID

from pydantic import BaseModel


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
