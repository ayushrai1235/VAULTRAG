from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db, set_tenant_context, set_user_context
from app.core.exceptions import ResourceNotFoundError
from app.core.security import create_access_token, create_refresh_token
from app.models.membership import TenantMembership
from app.models.tenant import Tenant
from app.schemas.auth import AuthenticatedUser
from app.schemas.tenant import TenantActivateResponse, TenantMembershipItem

router = APIRouter(prefix="/tenants", tags=["tenants"])


@router.get("", response_model=list[TenantMembershipItem])
async def list_tenants(
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[TenantMembershipItem]:
    """List all active tenant memberships for the authenticated user."""
    await set_user_context(db, str(user.user_id))
    rows = (
        await db.execute(
            select(TenantMembership, Tenant)
            .join(Tenant, Tenant.id == TenantMembership.tenant_id)
            .where(
                TenantMembership.user_id == user.user_id,
                TenantMembership.status == "active",
            )
        )
    ).all()
    return [
        TenantMembershipItem(
            tenant_id=tenant.id,
            tenant_name=tenant.name,
            tenant_slug=tenant.slug,
            isolation_tier=tenant.isolation_tier,
            roles=list(mem.roles),
            is_admin=mem.is_tenant_admin,
        )
        for mem, tenant in rows
    ]


@router.post("/{tenant_id}/activate", response_model=TenantActivateResponse)
async def activate_tenant(
    tenant_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TenantActivateResponse:
    """Validate active membership and issue a tenant-scoped JWT."""
    await set_tenant_context(db, str(tenant_id))
    row = (
        await db.execute(
            select(TenantMembership, Tenant)
            .join(Tenant, Tenant.id == TenantMembership.tenant_id)
            .where(
                TenantMembership.tenant_id == tenant_id,
                TenantMembership.user_id == user.user_id,
                TenantMembership.status == "active",
            )
        )
    ).first()
    if row is None:
        raise ResourceNotFoundError()

    mem, tenant = row
    access_token = create_access_token(
        user_id=user.user_id,
        tenant_id=tenant.id,
        roles=list(mem.roles),
    )
    # Refresh token can be refreshed cleanly via /auth/refresh as well
    _ = create_refresh_token(user_id=user.user_id, tenant_id=tenant.id)
    return TenantActivateResponse(
        access_token=access_token,
        active_tenant=TenantMembershipItem(
            tenant_id=tenant.id,
            tenant_name=tenant.name,
            tenant_slug=tenant.slug,
            isolation_tier=tenant.isolation_tier,
            roles=list(mem.roles),
            is_admin=mem.is_tenant_admin,
        ),
    )
