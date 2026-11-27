from uuid import uuid4

import pytest
from sqlalchemy import select, text

from app.core.config import get_settings
from app.core.database import create_engine_and_sessionmaker, set_tenant_context, set_user_context
from app.core.security import hash_password
from app.models.document import Document
from app.models.membership import TenantMembership
from app.models.tenant import Tenant
from app.models.user import User


@pytest.mark.asyncio
async def test_rls_enforced_for_vaultrag_app_role() -> None:
    """Verify PostgreSQL RLS isolates tenants when connecting as non-superuser vaultrag_app."""
    settings = get_settings()
    admin_url = settings.DATABASE_URL_MIGRATIONS
    if not admin_url:
        pytest.fail("DATABASE_URL_MIGRATIONS must be configured for RLS verification")

    admin_engine, admin_factory = create_engine_and_sessionmaker(admin_url)
    app_engine, app_factory = create_engine_and_sessionmaker(settings.DATABASE_URL)

    t1_id = uuid4()
    t2_id = uuid4()
    u_id = uuid4()
    d1_id = uuid4()
    d2_id = uuid4()

    try:
        # Seed two tenants and two documents as superuser
        async with admin_factory() as session, session.begin():
            session.add_all(
                [
                    Tenant(id=t1_id, name="Tenant A", slug=f"t-a-{t1_id.hex[:8]}"),
                    Tenant(id=t2_id, name="Tenant B", slug=f"t-b-{t2_id.hex[:8]}"),
                    User(
                        id=u_id,
                        email=f"rls-{u_id.hex[:8]}@example.com",
                        password_hash=hash_password("Secret123!"),
                    ),
                ]
            )
            await session.flush()
            session.add_all(
                [
                    TenantMembership(
                        tenant_id=t1_id, user_id=u_id, roles=["public"], status="active"
                    ),
                    Document(
                        id=d1_id,
                        tenant_id=t1_id,
                        owner_id=u_id,
                        title="Doc A",
                        mime_type="text/markdown",
                        storage_path="/tmp/a.md",
                        content_hash="a" * 64,
                        status="indexed",
                        active_version=1,
                    ),
                    Document(
                        id=d2_id,
                        tenant_id=t2_id,
                        owner_id=u_id,
                        title="Doc B",
                        mime_type="text/markdown",
                        storage_path="/tmp/b.md",
                        content_hash="b" * 64,
                        status="indexed",
                        active_version=1,
                    ),
                ]
            )

        # 1. Connect as vaultrag_app WITHOUT set_config -> 0 rows
        async with app_factory() as session, session.begin():
            rows = (await session.execute(select(Document))).scalars().all()
            assert rows == []

        # 2. Connect as vaultrag_app WITH set_config(tenant_A) -> only Doc A
        async with app_factory() as session, session.begin():
            await set_tenant_context(session, str(t1_id))
            rows = (await session.execute(select(Document))).scalars().all()
            assert [r.id for r in rows] == [d1_id]

        # 3. Connect as vaultrag_app WITH set_user_context -> discovers own memberships
        async with app_factory() as session, session.begin():
            await set_user_context(session, str(u_id))
            mems = (await session.execute(select(TenantMembership))).scalars().all()
            assert len(mems) == 1
            assert mems[0].tenant_id == t1_id
    finally:
        async with admin_factory() as session, session.begin():
            await session.execute(text("DELETE FROM tenants WHERE id IN (:t1, :t2)"), {"t1": t1_id, "t2": t2_id})
            await session.execute(text("DELETE FROM users WHERE id = :u"), {"u": u_id})
        await admin_engine.dispose()
        await app_engine.dispose()
