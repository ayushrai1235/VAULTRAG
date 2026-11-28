import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

import bcrypt
import jwt

from app.core.config import get_settings
from app.core.exceptions import AuthenticationError

MAX_PASSWORD_BYTES_LENGTH = 128


def generate_invite_token() -> str:
    """Generate a cryptographically random URL-safe invite token."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Return the SHA-256 hex digest of an opaque token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def hash_invite_token(token: str) -> str:
    """Return the SHA-256 hex digest of an invite token."""
    return hash_token(token)


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password[:MAX_PASSWORD_BYTES_LENGTH].encode("utf-8"), salt).decode("utf-8")


# Constant-time dummy bcrypt hash evaluated when login email does not exist
_DUMMY_BCRYPT_HASH = hash_password("VaultRAG-Dummy-Timing-Guard-9x!#")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash (capped at 128 chars)."""
    if len(password) > MAX_PASSWORD_BYTES_LENGTH:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def verify_dummy_password(password: str) -> None:
    """Execute a constant-time bcrypt comparison against a dummy hash."""
    verify_password(password[:MAX_PASSWORD_BYTES_LENGTH], _DUMMY_BCRYPT_HASH)


def create_access_token(
    user_id: UUID, tenant_id: UUID | None, roles: list[str]
) -> str:
    """Issue a short-lived JWT access token.

    Note: `roles` in the token is a read-only UI snapshot and is NEVER trusted
    for server-side authorization decisions.
    """
    settings = get_settings()
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "tid": str(tenant_id) if tenant_id else None,
        "roles": roles,
        "iat": now,
        "exp": now + timedelta(minutes=settings.JWT_ACCESS_EXPIRE_MINUTES),
        "iss": "vaultrag",
        "aud": "vaultrag-api",
        "type": "access",
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def create_refresh_token(
    user_id: UUID, tenant_id: UUID | None = None
) -> str:
    """Issue a long-lived JWT refresh token with unique jti for httpOnly cookie transport."""
    settings = get_settings()
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "tid": str(tenant_id) if tenant_id else None,
        "jti": uuid4().hex,
        "iat": now,
        "exp": now + timedelta(days=settings.JWT_REFRESH_EXPIRE_DAYS),
        "iss": "vaultrag",
        "aud": "vaultrag-api",
        "type": "refresh",
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_token(
    token: str, expected_type: Literal["access", "refresh"] = "access"
) -> dict[str, Any]:
    """Decode and strictly validate a VaultRAG JWT."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            issuer="vaultrag",
            audience="vaultrag-api",
            options={"require": ["sub", "exp", "iss", "aud", "type"]},
        )
    except jwt.PyJWTError as exc:
        raise AuthenticationError("Invalid or expired token") from exc

    if payload.get("type") != expected_type:
        raise AuthenticationError("Invalid token type")

    return payload
