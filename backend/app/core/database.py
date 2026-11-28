import ssl
from collections.abc import AsyncGenerator
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


def normalize_asyncpg_url(url: str) -> tuple[str, dict[str, Any]]:
    """Normalize cloud PostgreSQL URLs for SQLAlchemy asyncpg connections.

    Rewrites `postgres://` and `postgresql://` schemes to `postgresql+asyncpg://`,
    strips query parameters unsupported by asyncpg (`sslmode`, `channel_binding`),
    and returns `connect_args={"ssl": ssl.create_default_context()}` when SSL is requested.
    """
    normalized = url.strip()
    if normalized.startswith("postgres://"):
        normalized = "postgresql+asyncpg://" + normalized[len("postgres://") :]
    elif normalized.startswith("postgresql://"):
        normalized = "postgresql+asyncpg://" + normalized[len("postgresql://") :]

    parsed = urlsplit(normalized)
    raw_params = parse_qsl(parsed.query, keep_blank_values=True)
    connect_args: dict[str, Any] = {}
    kept_params: list[tuple[str, str]] = []
    use_ssl = False

    for key, val in raw_params:
        lowered = key.lower()
        if lowered == "sslmode":
            if val.lower() != "disable":
                use_ssl = True
            continue
        if lowered == "channel_binding":
            continue
        if lowered == "ssl":
            if val.lower() not in ("false", "0", "disable", ""):
                use_ssl = True
            continue
        kept_params.append((key, val))

    if use_ssl:
        connect_args["ssl"] = ssl.create_default_context()

    clean_query = urlencode(kept_params)
    clean_url = urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, clean_query, parsed.fragment)
    )
    return clean_url, connect_args


def create_engine_and_sessionmaker(
    database_url: str | None = None,
) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """Create an async SQLAlchemy engine and session factory."""
    settings = get_settings()
    raw_url = database_url or settings.DATABASE_URL
    url, connect_args = normalize_asyncpg_url(raw_url)
    eng = create_async_engine(url, pool_pre_ping=True, connect_args=connect_args)
    factory = async_sessionmaker(eng, expire_on_commit=False)
    return eng, factory


engine, async_session_factory = create_engine_and_sessionmaker()


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Yield an async database session."""
    async with async_session_factory() as session:
        yield session


async def set_tenant_context(session: AsyncSession, tenant_id: str) -> None:
    """Set transaction-scoped tenant context for PostgreSQL RLS policies.

    Uses `set_config(..., true)` so pooled connections never bleed tenant
    context across requests after transaction commit/rollback.
    """
    await session.execute(
        text("SELECT set_config('app.current_tenant_id', :tid, true)"),
        {"tid": str(tenant_id)},
    )


async def set_user_context(session: AsyncSession, user_id: str) -> None:
    """Set transaction-scoped user context for login/membership discovery RLS."""
    await session.execute(
        text("SELECT set_config('app.current_user_id', :uid, true)"),
        {"uid": str(user_id)},
    )


async def set_invite_token_context(session: AsyncSession, token_hash: str) -> None:
    """Set transaction-scoped invite token hash for invite lookup RLS."""
    await session.execute(
        text("SELECT set_config('app.current_invite_token_hash', :h, true)"),
        {"h": str(token_hash)},
    )
