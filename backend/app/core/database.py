from collections.abc import AsyncGenerator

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


def create_engine_and_sessionmaker(
    database_url: str | None = None,
) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """Create an async SQLAlchemy engine and session factory."""
    settings = get_settings()
    url = database_url or settings.DATABASE_URL
    eng = create_async_engine(url, pool_pre_ping=True)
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
