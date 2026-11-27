import asyncio
import time
from collections import defaultdict, deque
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.constants import DemoPersona
from app.core.database import get_db, set_user_context
from app.core.exceptions import (
    AuthenticationError,
    AuthzUnavailableError,
    VaultRAGError,
)
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    verify_password,
)
from app.models.membership import TenantMembership
from app.models.tenant import Tenant
from app.models.user import User
from app.schemas.auth import (
    DemoSwitchRequest,
    LoginRequest,
    LoginResponse,
    MembershipSummary,
    RefreshResponse,
)

# Synthetic demo persona -> (email, tenant_slug) mapping
_DEMO_PERSONA_MAP: dict[DemoPersona, tuple[str, str]] = {
    DemoPersona.ACME_ADMIN: ("admin@acme.demo", "acme"),
    DemoPersona.ACME_HR: ("hr@acme.demo", "acme"),
    DemoPersona.ACME_RESTRICTED: ("restricted@acme.demo", "acme"),
    DemoPersona.GLOBEX_ADMIN: ("admin@globex.demo", "globex"),
}

# Sliding-window in-memory IP rate limiter for /login (5 attempts / 60s / IP)
_LOGIN_WINDOW_SECONDS = 60.0
_LOGIN_MAX_ATTEMPTS = 5
_login_attempts: dict[str, deque[float]] = defaultdict(deque)


def reset_login_rate_limiter() -> None:
    """Clear login rate-limiter buckets (used in tests)."""
    _login_attempts.clear()


def _enforce_login_rate_limit(request: Request) -> None:
    client_ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    bucket = _login_attempts[client_ip]
    while bucket and now - bucket[0] > _LOGIN_WINDOW_SECONDS:
        bucket.popleft()
    if len(bucket) >= _LOGIN_MAX_ATTEMPTS:
        raise VaultRAGError(
            detail="Too many login attempts. Please try again shortly.",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )
    bucket.append(now)


def _set_refresh_cookie(response: Response, refresh_token: str) -> None:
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
        _enforce_login_rate_limit(request)

        try:
            async def _fetch_user_and_memberships() -> tuple[
                User | None, list[tuple[TenantMembership, Tenant]]
            ]:
                user_res = await db.execute(
                    select(User).where(User.email == body.email)
                )
                user_obj = user_res.scalar_one_or_none()
                if user_obj is None:
                    return None, []

                await set_user_context(db, str(user_obj.id))
                mem_res = await db.execute(
                    select(TenantMembership, Tenant)
                    .join(Tenant, Tenant.id == TenantMembership.tenant_id)
                    .where(
                        TenantMembership.user_id == user_obj.id,
                        TenantMembership.status == "active",
                    )
                )
                return user_obj, list(mem_res.all())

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

        memberships = [
            MembershipSummary(
                tenant_id=tenant.id,
                tenant_name=tenant.name,
                tenant_slug=tenant.slug,
                roles=list(mem.roles),
                is_admin=mem.is_tenant_admin,
            )
            for mem, tenant in membership_rows
        ]

        # Login is tenant-agnostic: tenant_id is None until /tenants/{id}/activate
        access_token = create_access_token(
            user_id=user.id, tenant_id=None, roles=[]
        )
        refresh_token = create_refresh_token(user_id=user.id, tenant_id=None)
        _set_refresh_cookie(response, refresh_token)

        return LoginResponse(access_token=access_token, memberships=memberships)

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
        _set_refresh_cookie(response, new_refresh)

        return RefreshResponse(access_token=new_access)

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
            _set_refresh_cookie(response, refresh_token)

            return LoginResponse(
                access_token=access_token,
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
