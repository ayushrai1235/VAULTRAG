import asyncio
from uuid import UUID

from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db, set_tenant_context, set_user_context
from app.core.exceptions import AuthenticationError, AuthzUnavailableError
from app.core.security import decode_token
from app.models.user import User
from app.schemas.auth import AuthenticatedUser

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)


async def get_current_user(
    token: str | None = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> AuthenticatedUser:
    """Fail-closed authentication dependency.

    1. Validates JWT signature, issuer, audience, expiry, and type == 'access'.
    2. Queries PostgreSQL for live user status ('active') with a strict timeout.
    3. Aborts with 503 AUTHZ_UNAVAILABLE on any DB failure or timeout.
    """
    if not token:
        raise AuthenticationError("Missing bearer token")

    payload = decode_token(token, expected_type="access")
    try:
        user_id = UUID(str(payload["sub"]))
        raw_tid = payload.get("tid")
        active_tenant_id = UUID(str(raw_tid)) if raw_tid else None
    except (KeyError, ValueError) as exc:
        raise AuthenticationError("Malformed token subject") from exc

    settings = get_settings()
    try:
        async def _load_user() -> User | None:
            await set_user_context(db, str(user_id))
            if active_tenant_id is not None:
                await set_tenant_context(db, str(active_tenant_id))
            result = await db.execute(select(User).where(User.id == user_id))
            return result.scalar_one_or_none()

        user = await asyncio.wait_for(
            _load_user(), timeout=settings.DB_AUTHZ_TIMEOUT_SECONDS
        )
    except (TimeoutError, SQLAlchemyError, OSError) as exc:
        raise AuthzUnavailableError() from exc

    if user is None or user.status != "active":
        raise AuthenticationError("User account is inactive or does not exist")

    return AuthenticatedUser(
        user_id=user.id,
        email=user.email,
        is_platform_operator=user.is_platform_operator,
        active_tenant_id=active_tenant_id,
    )
