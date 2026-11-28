import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.api.v1.auth import set_refresh_cookie
from app.core.config import get_settings
from app.core.database import get_db, set_tenant_context, set_user_context
from app.core.exceptions import (
    AuthzUnavailableError,
    ForbiddenError,
    ResourceNotFoundError,
    VaultRAGError,
)
from app.core.security import (
    create_access_token,
    create_refresh_token,
    generate_invite_token,
    hash_invite_token,
    hash_password,
)
from app.core.validators import (
    RESERVED_ROLES,
    normalize_company_slug,
    normalize_email,
    normalize_role_name,
    normalize_roles_list,
)
from app.models.audit import AuditLog
from app.models.chunk import DocumentChunk
from app.models.document import Document
from app.models.invite import TenantInvite
from app.models.membership import TenantMembership
from app.models.permission import DocumentPermission
from app.models.tenant import Tenant
from app.models.user import User
from app.schemas.auth import AuthenticatedUser
from app.schemas.tenant import (
    AddRoleRequest,
    AuditLogItem,
    AuditLogListResponse,
    CreateInviteRequest,
    CreateMemberRequest,
    CreateTenantRequest,
    InviteCreateResponse,
    InviteItem,
    MemberItem,
    TenantActivateResponse,
    TenantDetailResponse,
    TenantMembershipItem,
    TenantRolesResponse,
    UpdateMemberRequest,
    UpdateTenantRequest,
)
from app.services.audit import AuditService

router = APIRouter(prefix="/tenants", tags=["tenants"])
_audit = AuditService()


async def _resolve_target_membership(
    db: AsyncSession,
    user: AuthenticatedUser,
    tenant_id: UUID,
    *,
    require_admin: bool = True,
) -> tuple[TenantMembership, Tenant]:
    """Verify active membership (and optionally admin status) for `{tenant_id}`.

    Security invariants:
    - Cross-tenant requests (different active_tenant_id or no active membership)
      return uniform 404 ResourceNotFoundError (anti-enumeration).
    - Non-admin active members of `{tenant_id}` receive 403 ForbiddenError on
      admin-only endpoints.
    - DB failures/timeouts fail closed with 503 AuthzUnavailableError.
    """
    if user.active_tenant_id is not None and user.active_tenant_id != tenant_id:
        raise ResourceNotFoundError()

    settings = get_settings()
    try:
        async def _query() -> tuple[TenantMembership, Tenant] | None:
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
            return (row[0], row[1]) if row is not None else None

        result = await asyncio.wait_for(
            _query(), timeout=settings.DB_AUTHZ_TIMEOUT_SECONDS
        )
    except (TimeoutError, SQLAlchemyError, OSError) as exc:
        raise AuthzUnavailableError() from exc

    if result is None:
        raise ResourceNotFoundError()

    membership, tenant = result
    if require_admin and not membership.is_tenant_admin:
        raise ForbiddenError("Only tenant admins may perform this action")
    return membership, tenant


def _sync_custom_roles_on_tenant(tenant: Tenant, roles: list[str]) -> None:
    """Ensure any valid non-reserved roles assigned to members/invites appear in available_roles."""
    existing = set(tenant.available_roles or [])
    added = [r for r in roles if r not in RESERVED_ROLES and r not in existing]
    if added:
        tenant.available_roles = [*list(tenant.available_roles or []), *added]


async def _enforce_last_admin_safeguard(
    db: AsyncSession, tenant_id: UUID, target_user_id: UUID
) -> None:
    """Reject mutations that would leave a tenant with zero active tenant admins."""
    other_admins = int(
        (
            await db.execute(
                select(func.count())
                .select_from(TenantMembership)
                .where(
                    TenantMembership.tenant_id == tenant_id,
                    TenantMembership.is_tenant_admin.is_(True),
                    TenantMembership.status == "active",
                    TenantMembership.user_id != target_user_id,
                )
            )
        ).scalar_one()
    )
    if other_admins == 0:
        raise VaultRAGError(
            detail="Cannot remove, demote, or suspend the last active tenant admin.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )


async def _build_tenant_detail(db: AsyncSession, tenant: Tenant) -> TenantDetailResponse:
    await set_tenant_context(db, str(tenant.id))
    member_count = int(
        (
            await db.execute(
                select(func.count())
                .select_from(TenantMembership)
                .where(
                    TenantMembership.tenant_id == tenant.id,
                    TenantMembership.status == "active",
                )
            )
        ).scalar_one()
    )
    document_count = int(
        (
            await db.execute(
                select(func.count())
                .select_from(Document)
                .where(
                    Document.tenant_id == tenant.id,
                    Document.deleted_at.is_(None),
                )
            )
        ).scalar_one()
    )
    chunk_count = int(
        (
            await db.execute(
                select(func.count())
                .select_from(DocumentChunk)
                .where(DocumentChunk.tenant_id == tenant.id)
            )
        ).scalar_one()
    )
    return TenantDetailResponse(
        id=tenant.id,
        name=tenant.name,
        slug=tenant.slug,
        isolation_tier=tenant.isolation_tier,
        available_roles=list(tenant.available_roles or []),
        created_at=tenant.created_at,
        member_count=member_count,
        document_count=document_count,
        chunk_count=chunk_count,
    )


def _to_member_item(mem: TenantMembership, member_user: User) -> MemberItem:
    return MemberItem(
        user_id=member_user.id,
        full_name=member_user.full_name,
        email=member_user.email,
        roles=list(mem.roles),
        is_tenant_admin=mem.is_tenant_admin,
        status=mem.status,
        created_at=mem.created_at,
    )


def _to_invite_item(invite: TenantInvite, now: datetime | None = None) -> InviteItem:
    ref_now = now or datetime.now(UTC)
    effective_status = (
        "expired"
        if invite.status == "pending" and invite.expires_at <= ref_now
        else invite.status
    )
    return InviteItem(
        id=invite.id,
        tenant_id=invite.tenant_id,
        email=invite.email,
        roles=list(invite.roles),
        is_tenant_admin=invite.is_tenant_admin,
        status=effective_status,
        expires_at=invite.expires_at,
        created_at=invite.created_at,
    )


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
            .order_by(TenantMembership.created_at.asc())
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


@router.post(
    "",
    response_model=TenantActivateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_tenant(
    body: CreateTenantRequest,
    response: Response,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TenantActivateResponse:
    """Create a new company workspace for the authenticated user as founding admin."""
    name = body.name.strip()
    if not name:
        raise VaultRAGError(
            detail="Company name is required.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    slug = normalize_company_slug(name, body.slug)

    existing = (
        await db.execute(select(Tenant.id).where(Tenant.slug == slug))
    ).scalar_one_or_none()
    if existing is not None:
        raise VaultRAGError(
            detail="A company with this slug already exists.",
            status_code=status.HTTP_409_CONFLICT,
        )

    tenant = Tenant(name=name, slug=slug)
    db.add(tenant)
    await db.flush()

    await set_tenant_context(db, str(tenant.id))
    await set_user_context(db, str(user.user_id))

    membership = TenantMembership(
        tenant_id=tenant.id,
        user_id=user.user_id,
        roles=["admin", "public"],
        is_tenant_admin=True,
        status="active",
    )
    db.add(membership)
    await db.flush()

    await _audit.log(
        db,
        tenant_id=tenant.id,
        actor_user_id=user.user_id,
        action="company_created",
        resource_type="tenant",
        resource_ids=[str(tenant.id)],
        outcome="allow",
        metadata={"slug": tenant.slug},
    )
    await db.commit()

    access_token = create_access_token(
        user_id=user.user_id,
        tenant_id=tenant.id,
        roles=list(membership.roles),
    )
    refresh_token = create_refresh_token(user_id=user.user_id, tenant_id=tenant.id)
    set_refresh_cookie(response, refresh_token)

    return TenantActivateResponse(
        access_token=access_token,
        active_tenant=TenantMembershipItem(
            tenant_id=tenant.id,
            tenant_name=tenant.name,
            tenant_slug=tenant.slug,
            isolation_tier=tenant.isolation_tier,
            roles=list(membership.roles),
            is_admin=membership.is_tenant_admin,
        ),
    )


@router.post("/{tenant_id}/activate", response_model=TenantActivateResponse)
async def activate_tenant(
    tenant_id: UUID,
    response: Response,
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
    refresh_token = create_refresh_token(user_id=user.user_id, tenant_id=tenant.id)
    set_refresh_cookie(response, refresh_token)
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


@router.get("/{tenant_id}", response_model=TenantDetailResponse)
async def get_tenant_detail(
    tenant_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TenantDetailResponse:
    """Get company profile and live counts (tenant admin only)."""
    _, tenant = await _resolve_target_membership(db, user, tenant_id, require_admin=True)
    return await _build_tenant_detail(db, tenant)


@router.patch("/{tenant_id}", response_model=TenantDetailResponse)
async def update_tenant(
    tenant_id: UUID,
    body: UpdateTenantRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TenantDetailResponse:
    """Update company profile (tenant admin only)."""
    _, tenant = await _resolve_target_membership(db, user, tenant_id, require_admin=True)
    new_name = body.name.strip()
    if not new_name:
        raise VaultRAGError(
            detail="Company name cannot be empty.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    old_name = tenant.name
    tenant.name = new_name

    await _audit.log(
        db,
        tenant_id=tenant.id,
        actor_user_id=user.user_id,
        action="company_updated",
        resource_type="tenant",
        resource_ids=[str(tenant.id)],
        outcome="allow",
        metadata={"old_name": old_name, "new_name": new_name},
    )
    detail = await _build_tenant_detail(db, tenant)
    await db.commit()
    return detail


@router.get("/{tenant_id}/roles", response_model=TenantRolesResponse)
async def list_tenant_roles(
    tenant_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TenantRolesResponse:
    """Return available roles for the company (accessible to any active member)."""
    _, tenant = await _resolve_target_membership(db, user, tenant_id, require_admin=False)
    return TenantRolesResponse(
        tenant_id=tenant.id,
        available_roles=list(tenant.available_roles or []),
    )


@router.post(
    "/{tenant_id}/roles",
    response_model=TenantRolesResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_tenant_role(
    tenant_id: UUID,
    body: AddRoleRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TenantRolesResponse:
    """Add a normalized custom role to the company (tenant admin only)."""
    _, tenant = await _resolve_target_membership(db, user, tenant_id, require_admin=True)
    role = normalize_role_name(body.role)
    current = list(tenant.available_roles or [])
    if role in current or role == "admin":
        raise VaultRAGError(
            detail=f"Role '{role}' already exists.",
            status_code=status.HTTP_409_CONFLICT,
        )
    tenant.available_roles = [*current, role]

    await _audit.log(
        db,
        tenant_id=tenant.id,
        actor_user_id=user.user_id,
        action="role_created",
        resource_type="role",
        resource_ids=[role],
        outcome="allow",
    )
    await db.commit()
    return TenantRolesResponse(
        tenant_id=tenant.id,
        available_roles=list(tenant.available_roles),
    )


@router.delete("/{tenant_id}/roles/{role_name}", response_model=TenantRolesResponse)
async def delete_tenant_role(
    tenant_id: UUID,
    role_name: str,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TenantRolesResponse:
    """Delete a custom role and cleanly strip it from memberships and document ACLs."""
    _, tenant = await _resolve_target_membership(db, user, tenant_id, require_admin=True)
    normalized = role_name.strip().lower()
    if normalized in RESERVED_ROLES:
        raise VaultRAGError(
            detail=f"Reserved system role '{normalized}' cannot be deleted.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    current = list(tenant.available_roles or [])
    if normalized not in current:
        raise ResourceNotFoundError("Role not found")

    tenant.available_roles = [r for r in current if r != normalized]

    # Strip the deleted role from all memberships in this tenant
    memberships = (
        await db.execute(
            select(TenantMembership).where(TenantMembership.tenant_id == tenant_id)
        )
    ).scalars().all()
    for mem in memberships:
        if normalized in mem.roles:
            updated = [r for r in mem.roles if r != normalized]
            mem.roles = updated if updated else ["public"]

    # Remove document role permissions referencing the deleted role
    perms = (
        await db.execute(
            select(DocumentPermission).where(
                DocumentPermission.tenant_id == tenant_id,
                DocumentPermission.subject_type == "role",
                DocumentPermission.subject_id == normalized,
            )
        )
    ).scalars().all()
    for perm in perms:
        await db.delete(perm)

    await _audit.log(
        db,
        tenant_id=tenant.id,
        actor_user_id=user.user_id,
        action="role_deleted",
        resource_type="role",
        resource_ids=[normalized],
        outcome="allow",
    )
    await db.commit()
    return TenantRolesResponse(
        tenant_id=tenant.id,
        available_roles=list(tenant.available_roles),
    )


@router.get("/{tenant_id}/members", response_model=list[MemberItem])
async def list_members(
    tenant_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[MemberItem]:
    """List all members of the company workspace (tenant admin only)."""
    await _resolve_target_membership(db, user, tenant_id, require_admin=True)
    rows = (
        await db.execute(
            select(TenantMembership, User)
            .join(User, User.id == TenantMembership.user_id)
            .where(TenantMembership.tenant_id == tenant_id)
            .order_by(TenantMembership.created_at.asc())
        )
    ).all()
    return [_to_member_item(mem, u) for mem, u in rows]


@router.post(
    "/{tenant_id}/members",
    response_model=MemberItem,
    status_code=status.HTTP_201_CREATED,
)
async def create_member(
    tenant_id: UUID,
    body: CreateMemberRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MemberItem:
    """Directly provision a user (new or existing) into the company workspace."""
    _, tenant = await _resolve_target_membership(db, user, tenant_id, require_admin=True)
    email = normalize_email(body.email)
    full_name = body.full_name.strip()
    if not full_name:
        raise VaultRAGError(
            detail="Full name is required.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    roles = normalize_roles_list(body.roles, ensure_public=True)
    _sync_custom_roles_on_tenant(tenant, roles)

    target_user = (
        await db.execute(select(User).where(func.lower(User.email) == email))
    ).scalar_one_or_none()

    if target_user is None:
        if not body.temporary_password or len(body.temporary_password) < 8:
            raise VaultRAGError(
                detail="Temporary password (minimum 8 characters) is required for new users.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        target_user = User(
            email=email,
            full_name=full_name,
            password_hash=hash_password(body.temporary_password),
            status="active",
        )
        db.add(target_user)
        await db.flush()
    else:
        existing_mem = (
            await db.execute(
                select(TenantMembership).where(
                    TenantMembership.tenant_id == tenant_id,
                    TenantMembership.user_id == target_user.id,
                )
            )
        ).scalar_one_or_none()
        if existing_mem is not None:
            raise VaultRAGError(
                detail="User is already a member of this company.",
                status_code=status.HTTP_409_CONFLICT,
            )

    membership = TenantMembership(
        tenant_id=tenant_id,
        user_id=target_user.id,
        roles=roles,
        is_tenant_admin=body.is_tenant_admin,
        status="active",
    )
    db.add(membership)
    await db.flush()

    await _audit.log(
        db,
        tenant_id=tenant_id,
        actor_user_id=user.user_id,
        action="member_created",
        resource_type="member",
        resource_ids=[str(target_user.id)],
        outcome="allow",
        metadata={"roles": roles, "is_tenant_admin": body.is_tenant_admin},
    )
    await db.commit()
    return _to_member_item(membership, target_user)


@router.patch("/{tenant_id}/members/{member_user_id}", response_model=MemberItem)
async def update_member(
    tenant_id: UUID,
    member_user_id: UUID,
    body: UpdateMemberRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MemberItem:
    """Update a member's roles, admin flag, or active/suspended status."""
    _, tenant = await _resolve_target_membership(db, user, tenant_id, require_admin=True)
    row = (
        await db.execute(
            select(TenantMembership, User)
            .join(User, User.id == TenantMembership.user_id)
            .where(
                TenantMembership.tenant_id == tenant_id,
                TenantMembership.user_id == member_user_id,
            )
        )
    ).first()
    if row is None:
        raise ResourceNotFoundError("Member not found")

    target_mem, target_user = row
    next_is_admin = (
        body.is_tenant_admin
        if body.is_tenant_admin is not None
        else target_mem.is_tenant_admin
    )
    next_status = body.status if body.status is not None else target_mem.status

    if (
        target_mem.is_tenant_admin
        and target_mem.status == "active"
        and (not next_is_admin or next_status != "active")
    ):
        await _enforce_last_admin_safeguard(db, tenant_id, member_user_id)

    if body.roles is not None:
        roles = normalize_roles_list(body.roles, ensure_public=True)
        _sync_custom_roles_on_tenant(tenant, roles)
        target_mem.roles = roles

    if body.is_tenant_admin is not None:
        target_mem.is_tenant_admin = body.is_tenant_admin
    if body.status is not None:
        target_mem.status = body.status

    await _audit.log(
        db,
        tenant_id=tenant_id,
        actor_user_id=user.user_id,
        action="member_updated",
        resource_type="member",
        resource_ids=[str(member_user_id)],
        outcome="allow",
        metadata={
            "roles": list(target_mem.roles),
            "is_tenant_admin": target_mem.is_tenant_admin,
            "status": target_mem.status,
        },
    )
    await db.commit()
    return _to_member_item(target_mem, target_user)


@router.delete("/{tenant_id}/members/{member_user_id}")
async def remove_member(
    tenant_id: UUID,
    member_user_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Remove a member from the company workspace (enforces last-admin safeguard)."""
    await _resolve_target_membership(db, user, tenant_id, require_admin=True)
    target_mem = (
        await db.execute(
            select(TenantMembership).where(
                TenantMembership.tenant_id == tenant_id,
                TenantMembership.user_id == member_user_id,
            )
        )
    ).scalar_one_or_none()
    if target_mem is None:
        raise ResourceNotFoundError("Member not found")

    if target_mem.is_tenant_admin and target_mem.status == "active":
        await _enforce_last_admin_safeguard(db, tenant_id, member_user_id)

    await db.delete(target_mem)
    await _audit.log(
        db,
        tenant_id=tenant_id,
        actor_user_id=user.user_id,
        action="member_removed",
        resource_type="member",
        resource_ids=[str(member_user_id)],
        outcome="allow",
    )
    await db.commit()
    return {"status": "removed"}


@router.get("/{tenant_id}/invites", response_model=list[InviteItem])
async def list_invites(
    tenant_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[InviteItem]:
    """List workspace invites (never exposes token_hash)."""
    await _resolve_target_membership(db, user, tenant_id, require_admin=True)
    rows = (
        await db.execute(
            select(TenantInvite)
            .where(TenantInvite.tenant_id == tenant_id)
            .order_by(TenantInvite.created_at.desc())
        )
    ).scalars().all()
    now = datetime.now(UTC)
    return [_to_invite_item(inv, now=now) for inv in rows]


@router.post(
    "/{tenant_id}/invites",
    response_model=InviteCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_invite(
    tenant_id: UUID,
    body: CreateInviteRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> InviteCreateResponse:
    """Create a one-time hashed workspace invite returning the raw token ONCE."""
    _, tenant = await _resolve_target_membership(db, user, tenant_id, require_admin=True)
    email = normalize_email(body.email)
    roles = normalize_roles_list(body.roles, ensure_public=False)
    _sync_custom_roles_on_tenant(tenant, roles)

    raw_token = generate_invite_token()
    token_hash = hash_invite_token(raw_token)
    expires_at = datetime.now(UTC) + timedelta(days=body.expires_in_days)

    invite = TenantInvite(
        tenant_id=tenant_id,
        email=email,
        roles=roles,
        is_tenant_admin=body.is_tenant_admin,
        token_hash=token_hash,
        invited_by_user_id=user.user_id,
        status="pending",
        expires_at=expires_at,
    )
    db.add(invite)
    await db.flush()

    await _audit.log(
        db,
        tenant_id=tenant_id,
        actor_user_id=user.user_id,
        action="invite_created",
        resource_type="invite",
        resource_ids=[str(invite.id)],
        outcome="allow",
        metadata={"roles": roles, "is_tenant_admin": body.is_tenant_admin},
    )
    await db.commit()
    return InviteCreateResponse(
        id=invite.id,
        tenant_id=invite.tenant_id,
        email=invite.email,
        roles=list(invite.roles),
        is_tenant_admin=invite.is_tenant_admin,
        status=invite.status,
        expires_at=invite.expires_at,
        created_at=invite.created_at,
        invite_token=raw_token,
        invite_path=f"/invite?token={raw_token}",
    )


@router.delete("/{tenant_id}/invites/{invite_id}")
async def revoke_invite(
    tenant_id: UUID,
    invite_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Revoke a pending workspace invite."""
    await _resolve_target_membership(db, user, tenant_id, require_admin=True)
    invite = (
        await db.execute(
            select(TenantInvite).where(
                TenantInvite.id == invite_id,
                TenantInvite.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if invite is None:
        raise ResourceNotFoundError("Invite not found")
    if invite.status != "pending":
        raise VaultRAGError(
            detail=f"Cannot revoke invite with status '{invite.status}'.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    invite.status = "revoked"
    await _audit.log(
        db,
        tenant_id=tenant_id,
        actor_user_id=user.user_id,
        action="invite_revoked",
        resource_type="invite",
        resource_ids=[str(invite.id)],
        outcome="allow",
    )
    await db.commit()
    return {"status": "revoked"}


@router.get("/{tenant_id}/audit-logs", response_model=AuditLogListResponse)
async def list_audit_logs(
    tenant_id: UUID,
    action: str | None = Query(default=None),
    outcome: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AuditLogListResponse:
    """List paginated security audit events for the active tenant (admin only)."""
    await _resolve_target_membership(db, user, tenant_id, require_admin=True)

    base_stmt = select(AuditLog).where(AuditLog.tenant_id == tenant_id)
    if action:
        base_stmt = base_stmt.where(AuditLog.action == action.strip())
    if outcome:
        base_stmt = base_stmt.where(AuditLog.outcome == outcome.strip())

    total = int(
        (await db.execute(select(func.count()).select_from(base_stmt.subquery()))).scalar_one()
    )

    query_stmt = (
        select(AuditLog, User.email, User.full_name)
        .outerjoin(User, User.id == AuditLog.actor_user_id)
        .where(AuditLog.tenant_id == tenant_id)
    )
    if action:
        query_stmt = query_stmt.where(AuditLog.action == action.strip())
    if outcome:
        query_stmt = query_stmt.where(AuditLog.outcome == outcome.strip())

    rows = (
        await db.execute(
            query_stmt.order_by(AuditLog.created_at.desc()).limit(limit).offset(offset)
        )
    ).all()

    items = [
        AuditLogItem(
            id=log.id,
            tenant_id=log.tenant_id,
            actor_user_id=log.actor_user_id,
            actor_email=actor_email,
            actor_name=actor_name,
            action=log.action,
            resource_type=log.resource_type,
            resource_ids=list(log.resource_ids or []),
            outcome=log.outcome,
            trace_id=log.trace_id,
            metadata_json=log.metadata_json,
            created_at=log.created_at,
        )
        for log, actor_email, actor_name in rows
    ]
    return AuditLogListResponse(items=items, total=total, limit=limit, offset=offset)
