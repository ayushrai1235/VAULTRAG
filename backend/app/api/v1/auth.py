import asyncio
import time
from collections import defaultdict, deque
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, oauth2_scheme
from app.core.config import get_settings
from app.core.constants import DemoPersona
from app.core.database import (
    get_db,
    set_invite_token_context,
    set_tenant_context,
    set_user_context,
)
from app.core.exceptions import (
    AuthenticationError,
    AuthzUnavailableError,
    ResourceNotFoundError,
    VaultRAGError,
)
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_invite_token,
    hash_password,
    verify_password,
)
from app.core.validators import normalize_company_slug, normalize_email
from app.models.invite import TenantInvite
from app.models.membership import TenantMembership
from app.models.tenant import Tenant
from app.models.user import User
from app.schemas.auth import (
    AcceptInviteRequest,
    AuthenticatedUser,
    AuthSessionResponse,
    ChangePasswordRequest,
    DemoSwitchRequest,
    LoginRequest,
    LoginResponse,
    MembershipSummary,
    RefreshResponse,
    RegisterCompanyRequest,
    RegisterRequest,
    UserSummary,
)
from app.services.audit import AuditService

# Synthetic demo persona -> (email, tenant_slug) mapping
_DEMO_PERSONA_MAP: dict[DemoPersona, tuple[str, str]] = {
    DemoPersona.ACME_ADMIN: ("admin@acme.demo", "acme"),
    DemoPersona.ACME_HR: ("hr@acme.demo", "acme"),
    DemoPersona.ACME_RESTRICTED: ("restricted@acme.demo", "acme"),
    DemoPersona.GLOBEX_ADMIN: ("admin@globex.demo", "globex"),
}

# Sliding-window in-memory IP rate limiters
_RATE_WINDOW_SECONDS = 60.0
_LOGIN_MAX_ATTEMPTS = 5
_REGISTER_MAX_ATTEMPTS = 10
_login_attempts: dict[str, deque[float]] = defaultdict(deque)
_register_attempts: dict[str, deque[float]] = defaultdict(deque)
_audit = AuditService()


def reset_login_rate_limiter() -> None:
    """Clear auth rate-limiter buckets (used in tests)."""
    _login_attempts.clear()
    _register_attempts.clear()


def _enforce_rate_limit(
    buckets: dict[str, deque[float]],
    request: Request,
    max_attempts: int,
    detail: str,
) -> None:
    client_ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    bucket = buckets[client_ip]
    while bucket and now - bucket[0] > _RATE_WINDOW_SECONDS:
        bucket.popleft()
    if len(bucket) >= max_attempts:
        raise VaultRAGError(
            detail=detail,
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )
    bucket.append(now)


def set_refresh_cookie(response: Response, refresh_token: str) -> None:
    """Set the httpOnly refresh_token cookie scoped to /api/v1/auth."""
    settings = get_settings()
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=(settings.APP_ENV == "production"),
        samesite="strict",
        max_age=settings.JWT_REFRESH_EXPIRE_DAYS * 86400,
        path="/api/v1/auth",
    )


def _to_user_summary(user: User) -> UserSummary:
    return UserSummary(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        status=user.status,
    )


def _to_membership_summaries(
    rows: list[tuple[TenantMembership, Tenant]],
) -> list[MembershipSummary]:
    return [
        MembershipSummary(
            tenant_id=tenant.id,
            tenant_name=tenant.name,
            tenant_slug=tenant.slug,
            roles=list(mem.roles),
            is_admin=mem.is_tenant_admin,
        )
        for mem, tenant in rows
    ]


async def _load_active_memberships(
    db: AsyncSession, user_id: UUID
) -> list[tuple[TenantMembership, Tenant]]:
    await set_user_context(db, str(user_id))
    res = await db.execute(
        select(TenantMembership, Tenant)
        .join(Tenant, Tenant.id == TenantMembership.tenant_id)
        .where(
            TenantMembership.user_id == user_id,
            TenantMembership.status == "active",
        )
        .order_by(TenantMembership.created_at.asc())
    )
    return list(res.all())


async def _validate_pending_invite(
    db: AsyncSession, raw_token: str
) -> TenantInvite:
    """Lookup an invite by SHA-256 hash under RLS invite-token context."""
    token_hash = hash_invite_token(raw_token.strip())
    await set_invite_token_context(db, token_hash)
    invite = (
        await db.execute(
            select(TenantInvite).where(TenantInvite.token_hash == token_hash)
        )
    ).scalar_one_or_none()
    if invite is None:
        raise ResourceNotFoundError("Invite not found")
    if invite.status != "pending":
        raise VaultRAGError(
            detail=f"This invite is no longer valid (status: {invite.status}).",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    if invite.expires_at <= datetime.now(UTC):
        invite.status = "expired"
        await db.commit()
        raise VaultRAGError(
            detail="This invite has expired.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return invite


def build_auth_router() -> APIRouter:
    """Construct the auth router; demo endpoints are omitted outside APP_ENV=demo."""
    settings = get_settings()
    router = APIRouter(prefix="/auth", tags=["auth"])

    @router.post("/login", response_model=LoginResponse)
    async def login(
        body: LoginRequest,
        request: Request,
        response: Response,
        db: AsyncSession = Depends(get_db),
    ) -> LoginResponse:
        _enforce_rate_limit(
            _login_attempts,
            request,
            _LOGIN_MAX_ATTEMPTS,
            "Too many login attempts. Please try again shortly.",
        )
        email = body.email.strip().lower()

        try:
            async def _fetch_user_and_memberships() -> tuple[
                User | None, list[tuple[TenantMembership, Tenant]]
            ]:
                user_res = await db.execute(
                    select(User).where(func.lower(User.email) == email)
                )
                user_obj = user_res.scalar_one_or_none()
                if user_obj is None:
                    return None, []
                rows = await _load_active_memberships(db, user_obj.id)
                return user_obj, rows

            user, membership_rows = await asyncio.wait_for(
                _fetch_user_and_memberships(),
                timeout=settings.DB_AUTHZ_TIMEOUT_SECONDS,
            )
        except (TimeoutError, SQLAlchemyError, OSError) as exc:
            raise AuthzUnavailableError() from exc

        if (
            user is None
            or user.status != "active"
            or not verify_password(body.password, user.password_hash)
        ):
            raise AuthenticationError("Invalid email or password")

        memberships = _to_membership_summaries(membership_rows)

        # Login is tenant-agnostic: tenant_id is None until /tenants/{id}/activate
        access_token = create_access_token(
            user_id=user.id, tenant_id=None, roles=[]
        )
        refresh_token = create_refresh_token(user_id=user.id, tenant_id=None)
        set_refresh_cookie(response, refresh_token)

        return LoginResponse(
            access_token=access_token,
            user=_to_user_summary(user),
            memberships=memberships,
        )

    @router.post(
        "/register-company",
        response_model=AuthSessionResponse,
        status_code=status.HTTP_201_CREATED,
    )
    async def register_company(
        body: RegisterCompanyRequest,
        request: Request,
        response: Response,
        db: AsyncSession = Depends(get_db),
    ) -> AuthSessionResponse:
        _enforce_rate_limit(
            _register_attempts,
            request,
            _REGISTER_MAX_ATTEMPTS,
            "Too many registration attempts. Please try again shortly.",
        )
        email = normalize_email(body.email)
        full_name = body.full_name.strip()
        company_name = body.company_name.strip()
        if not full_name or not company_name:
            raise VaultRAGError(
                detail="Full name and company name are required.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        slug = normalize_company_slug(company_name, body.company_slug)

        try:
            existing_user = (
                await db.execute(select(User.id).where(func.lower(User.email) == email))
            ).scalar_one_or_none()
            if existing_user is not None:
                raise VaultRAGError(
                    detail="An account with this email already exists.",
                    status_code=status.HTTP_409_CONFLICT,
                )

            existing_tenant = (
                await db.execute(select(Tenant.id).where(Tenant.slug == slug))
            ).scalar_one_or_none()
            if existing_tenant is not None:
                raise VaultRAGError(
                    detail="A company with this slug already exists.",
                    status_code=status.HTTP_409_CONFLICT,
                )

            user = User(
                email=email,
                full_name=full_name,
                password_hash=hash_password(body.password),
                status="active",
            )
            tenant = Tenant(name=company_name, slug=slug)
            db.add(user)
            db.add(tenant)
            await db.flush()

            await set_tenant_context(db, str(tenant.id))
            await set_user_context(db, str(user.id))

            membership = TenantMembership(
                tenant_id=tenant.id,
                user_id=user.id,
                roles=["admin", "public"],
                is_tenant_admin=True,
                status="active",
            )
            db.add(membership)
            await db.flush()

            await _audit.log(
                db,
                tenant_id=tenant.id,
                actor_user_id=user.id,
                action="company_created",
                resource_type="tenant",
                resource_ids=[str(tenant.id)],
                outcome="allow",
                metadata={"slug": tenant.slug},
            )
            await db.commit()
        except VaultRAGError:
            raise
        except (TimeoutError, SQLAlchemyError, OSError) as exc:
            await db.rollback()
            raise AuthzUnavailableError() from exc

        active_summary = MembershipSummary(
            tenant_id=tenant.id,
            tenant_name=tenant.name,
            tenant_slug=tenant.slug,
            roles=list(membership.roles),
            is_admin=membership.is_tenant_admin,
        )
        access_token = create_access_token(
            user_id=user.id, tenant_id=tenant.id, roles=list(membership.roles)
        )
        refresh_token = create_refresh_token(user_id=user.id, tenant_id=tenant.id)
        set_refresh_cookie(response, refresh_token)

        return AuthSessionResponse(
            access_token=access_token,
            user=_to_user_summary(user),
            active_tenant=active_summary,
            memberships=[active_summary],
        )

    @router.post(
        "/register",
        response_model=AuthSessionResponse,
        status_code=status.HTTP_201_CREATED,
    )
    async def register_user(
        body: RegisterRequest,
        request: Request,
        response: Response,
        db: AsyncSession = Depends(get_db),
    ) -> AuthSessionResponse:
        _enforce_rate_limit(
            _register_attempts,
            request,
            _REGISTER_MAX_ATTEMPTS,
            "Too many registration attempts. Please try again shortly.",
        )
        email = normalize_email(body.email)
        full_name = body.full_name.strip()
        if not full_name:
            raise VaultRAGError(
                detail="Full name is required.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        invite_token = body.invite_token.strip() if body.invite_token else ""

        try:
            existing_user = (
                await db.execute(select(User.id).where(func.lower(User.email) == email))
            ).scalar_one_or_none()
            if existing_user is not None:
                raise VaultRAGError(
                    detail="An account with this email already exists.",
                    status_code=status.HTTP_409_CONFLICT,
                )

            invite: TenantInvite | None = None
            invited_tenant: Tenant | None = None
            if invite_token:
                invite = await _validate_pending_invite(db, invite_token)
                invited_tenant = (
                    await db.execute(
                        select(Tenant).where(Tenant.id == invite.tenant_id)
                    )
                ).scalar_one_or_none()
                if invited_tenant is None:
                    raise ResourceNotFoundError("Invite tenant not found")

            user = User(
                email=email,
                full_name=full_name,
                password_hash=hash_password(body.password),
                status="active",
            )
            db.add(user)
            await db.flush()

            active_summary: MembershipSummary | None = None
            memberships: list[MembershipSummary] = []

            if invite is not None and invited_tenant is not None:
                await set_tenant_context(db, str(invited_tenant.id))
                await set_user_context(db, str(user.id))
                membership = TenantMembership(
                    tenant_id=invited_tenant.id,
                    user_id=user.id,
                    roles=list(invite.roles),
                    is_tenant_admin=invite.is_tenant_admin,
                    status="active",
                )
                db.add(membership)
                invite.status = "accepted"
                await db.flush()
                await _audit.log(
                    db,
                    tenant_id=invited_tenant.id,
                    actor_user_id=user.id,
                    action="invite_accepted",
                    resource_type="invite",
                    resource_ids=[str(invite.id)],
                    outcome="allow",
                    metadata={"roles": list(invite.roles)},
                )
                active_summary = MembershipSummary(
                    tenant_id=invited_tenant.id,
                    tenant_name=invited_tenant.name,
                    tenant_slug=invited_tenant.slug,
                    roles=list(membership.roles),
                    is_admin=membership.is_tenant_admin,
                )
                memberships = [active_summary]

            await db.commit()
        except VaultRAGError:
            raise
        except (TimeoutError, SQLAlchemyError, OSError) as exc:
            await db.rollback()
            raise AuthzUnavailableError() from exc

        if active_summary is not None:
            access_token = create_access_token(
                user_id=user.id,
                tenant_id=active_summary.tenant_id,
                roles=active_summary.roles,
            )
            refresh_token = create_refresh_token(
                user_id=user.id, tenant_id=active_summary.tenant_id
            )
        else:
            access_token = create_access_token(
                user_id=user.id, tenant_id=None, roles=[]
            )
            refresh_token = create_refresh_token(user_id=user.id, tenant_id=None)

        set_refresh_cookie(response, refresh_token)
        return AuthSessionResponse(
            access_token=access_token,
            user=_to_user_summary(user),
            active_tenant=active_summary,
            memberships=memberships,
        )

    @router.post("/accept-invite", response_model=AuthSessionResponse)
    async def accept_invite(
        body: AcceptInviteRequest,
        response: Response,
        bearer_token: str | None = Depends(oauth2_scheme),
        db: AsyncSession = Depends(get_db),
    ) -> AuthSessionResponse:
        authed: AuthenticatedUser | None = None
        if bearer_token:
            authed = await get_current_user(token=bearer_token, db=db)

        try:
            invite = await _validate_pending_invite(db, body.token)
            invited_tenant = (
                await db.execute(select(Tenant).where(Tenant.id == invite.tenant_id))
            ).scalar_one_or_none()
            if invited_tenant is None:
                raise ResourceNotFoundError("Invite tenant not found")

            user: User | None = None
            if authed is not None:
                user = (
                    await db.execute(select(User).where(User.id == authed.user_id))
                ).scalar_one_or_none()
                if user is None or user.status != "active":
                    raise AuthenticationError("User account is inactive")
            else:
                invite_email = invite.email.strip().lower()
                existing_user = (
                    await db.execute(
                        select(User).where(func.lower(User.email) == invite_email)
                    )
                ).scalar_one_or_none()
                if existing_user is not None:
                    raise VaultRAGError(
                        detail="An account with this email already exists. Please sign in to accept this invite.",
                        status_code=status.HTTP_409_CONFLICT,
                    )
                full_name = (body.full_name or "").strip()
                if not full_name:
                    raise VaultRAGError(
                        detail="Full name is required to create your account.",
                        status_code=status.HTTP_400_BAD_REQUEST,
                    )
                if not body.password or len(body.password) < 8:
                    raise VaultRAGError(
                        detail="Password must be at least 8 characters.",
                        status_code=status.HTTP_400_BAD_REQUEST,
                    )
                user = User(
                    email=invite_email,
                    full_name=full_name,
                    password_hash=hash_password(body.password),
                    status="active",
                )
                db.add(user)
                await db.flush()

            await set_tenant_context(db, str(invited_tenant.id))
            await set_user_context(db, str(user.id))

            existing_mem = (
                await db.execute(
                    select(TenantMembership).where(
                        TenantMembership.tenant_id == invited_tenant.id,
                        TenantMembership.user_id == user.id,
                    )
                )
            ).scalar_one_or_none()
            if existing_mem is not None:
                if existing_mem.status == "active":
                    raise VaultRAGError(
                        detail="You are already an active member of this company.",
                        status_code=status.HTTP_409_CONFLICT,
                    )
                existing_mem.roles = list(invite.roles)
                existing_mem.is_tenant_admin = invite.is_tenant_admin
                existing_mem.status = "active"
                membership = existing_mem
            else:
                membership = TenantMembership(
                    tenant_id=invited_tenant.id,
                    user_id=user.id,
                    roles=list(invite.roles),
                    is_tenant_admin=invite.is_tenant_admin,
                    status="active",
                )
                db.add(membership)

            invite.status = "accepted"
            await db.flush()
            await _audit.log(
                db,
                tenant_id=invited_tenant.id,
                actor_user_id=user.id,
                action="invite_accepted",
                resource_type="invite",
                resource_ids=[str(invite.id)],
                outcome="allow",
                metadata={"roles": list(invite.roles)},
            )
            membership_rows = await _load_active_memberships(db, user.id)
            await db.commit()
        except VaultRAGError:
            raise
        except (TimeoutError, SQLAlchemyError, OSError) as exc:
            await db.rollback()
            raise AuthzUnavailableError() from exc

        memberships = _to_membership_summaries(membership_rows)
        active_summary = MembershipSummary(
            tenant_id=invited_tenant.id,
            tenant_name=invited_tenant.name,
            tenant_slug=invited_tenant.slug,
            roles=list(membership.roles),
            is_admin=membership.is_tenant_admin,
        )
        access_token = create_access_token(
            user_id=user.id,
            tenant_id=invited_tenant.id,
            roles=list(membership.roles),
        )
        refresh_token = create_refresh_token(
            user_id=user.id, tenant_id=invited_tenant.id
        )
        set_refresh_cookie(response, refresh_token)

        return AuthSessionResponse(
            access_token=access_token,
            user=_to_user_summary(user),
            active_tenant=active_summary,
            memberships=memberships,
        )

    @router.post("/change-password")
    async def change_password(
        body: ChangePasswordRequest,
        user: AuthenticatedUser = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ) -> dict[str, str]:
        try:
            db_user = (
                await db.execute(select(User).where(User.id == user.user_id))
            ).scalar_one_or_none()
            if db_user is None or db_user.status != "active":
                raise AuthenticationError("User account is inactive or does not exist")

            if not verify_password(body.current_password, db_user.password_hash):
                raise VaultRAGError(
                    detail="Current password is incorrect.",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )

            db_user.password_hash = hash_password(body.new_password)
            if user.active_tenant_id is not None:
                await _audit.log(
                    db,
                    tenant_id=user.active_tenant_id,
                    actor_user_id=user.user_id,
                    action="password_changed",
                    resource_type="user",
                    resource_ids=[str(user.user_id)],
                    outcome="allow",
                )
            await db.commit()
        except VaultRAGError:
            raise
        except (TimeoutError, SQLAlchemyError, OSError) as exc:
            await db.rollback()
            raise AuthzUnavailableError() from exc

        return {"status": "password_updated"}

    @router.post("/refresh", response_model=RefreshResponse)
    async def refresh(
        response: Response,
        refresh_token: str | None = Cookie(default=None),
        db: AsyncSession = Depends(get_db),
    ) -> RefreshResponse:
        if not refresh_token:
            raise AuthenticationError("Missing refresh token")

        payload = decode_token(refresh_token, expected_type="refresh")
        try:
            user_id = UUID(str(payload["sub"]))
            raw_tid = payload.get("tid")
            tenant_id = UUID(str(raw_tid)) if raw_tid else None
        except (KeyError, ValueError) as exc:
            raise AuthenticationError("Malformed refresh token") from exc

        try:
            async def _load() -> tuple[User | None, TenantMembership | None]:
                await set_user_context(db, str(user_id))
                u = (
                    await db.execute(select(User).where(User.id == user_id))
                ).scalar_one_or_none()
                mem = None
                if u is not None and tenant_id is not None:
                    mem = (
                        await db.execute(
                            select(TenantMembership).where(
                                TenantMembership.user_id == user_id,
                                TenantMembership.tenant_id == tenant_id,
                                TenantMembership.status == "active",
                            )
                        )
                    ).scalar_one_or_none()
                return u, mem

            user, membership = await asyncio.wait_for(
                _load(), timeout=settings.DB_AUTHZ_TIMEOUT_SECONDS
            )
        except (TimeoutError, SQLAlchemyError, OSError) as exc:
            raise AuthzUnavailableError() from exc

        if user is None or user.status != "active":
            raise AuthenticationError("User account is inactive or does not exist")

        effective_tid = membership.tenant_id if membership is not None else None
        roles = list(membership.roles) if membership is not None else []
        new_access = create_access_token(
            user_id=user.id, tenant_id=effective_tid, roles=roles
        )
        new_refresh = create_refresh_token(user_id=user.id, tenant_id=effective_tid)
        set_refresh_cookie(response, new_refresh)

        return RefreshResponse(access_token=new_access)

    @router.get("/config")
    async def auth_config() -> dict[str, bool]:
        """Expose non-sensitive auth UI capabilities (e.g., isolated demo mode)."""
        return {"demo_mode": settings.APP_ENV == "demo"}

    @router.post("/logout")
    async def logout(response: Response) -> dict[str, str]:
        """Clear the httpOnly refresh_token cookie."""
        response.delete_cookie(
            key="refresh_token",
            path="/api/v1/auth",
            httponly=True,
            secure=(settings.APP_ENV == "production"),
            samesite="strict",
        )
        return {"status": "logged_out"}

    if settings.APP_ENV == "demo":

        @router.post("/demo-switch", response_model=LoginResponse)
        async def demo_switch(
            body: DemoSwitchRequest,
            response: Response,
            db: AsyncSession = Depends(get_db),
        ) -> LoginResponse:
            email, tenant_slug = _DEMO_PERSONA_MAP[body.demo_persona_id]
            try:
                async def _load_persona() -> tuple[
                    User | None, Tenant | None, TenantMembership | None
                ]:
                    u = (
                        await db.execute(select(User).where(User.email == email))
                    ).scalar_one_or_none()
                    t = (
                        await db.execute(select(Tenant).where(Tenant.slug == tenant_slug))
                    ).scalar_one_or_none()
                    if u is None or t is None:
                        return u, t, None
                    await set_user_context(db, str(u.id))
                    m = (
                        await db.execute(
                            select(TenantMembership).where(
                                TenantMembership.user_id == u.id,
                                TenantMembership.tenant_id == t.id,
                                TenantMembership.status == "active",
                            )
                        )
                    ).scalar_one_or_none()
                    return u, t, m

                user, tenant, membership = await asyncio.wait_for(
                    _load_persona(), timeout=settings.DB_AUTHZ_TIMEOUT_SECONDS
                )
            except (TimeoutError, SQLAlchemyError, OSError) as exc:
                raise AuthzUnavailableError() from exc

            if user is None or tenant is None or membership is None:
                raise AuthenticationError("Demo persona not seeded")

            access_token = create_access_token(
                user_id=user.id, tenant_id=tenant.id, roles=list(membership.roles)
            )
            refresh_token = create_refresh_token(user_id=user.id, tenant_id=tenant.id)
            set_refresh_cookie(response, refresh_token)

            return LoginResponse(
                access_token=access_token,
                user=_to_user_summary(user),
                memberships=[
                    MembershipSummary(
                        tenant_id=tenant.id,
                        tenant_name=tenant.name,
                        tenant_slug=tenant.slug,
                        roles=list(membership.roles),
                        is_admin=membership.is_tenant_admin,
                    )
                ],
            )

    return router
