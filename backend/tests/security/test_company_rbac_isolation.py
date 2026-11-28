from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from app.api.v1.auth import reset_login_rate_limiter
from app.api.v1.chat import get_orchestrator
from app.core.config import get_settings
from app.core.database import (
    create_engine_and_sessionmaker,
    set_invite_token_context,
    set_tenant_context,
)
from app.core.security import generate_invite_token, hash_invite_token
from app.main import create_app
from app.models.invite import TenantInvite
from app.services.orchestrator import QueryOrchestrator
from app.services.qdrant_client import QdrantService
from app.services.retrieval import RetrievalService
from tests.integration.helpers import (
    FakeEmbeddingService,
    FakeRerankingService,
    FakeSemanticVerifier,
    seed_indexed_doc,
)


@pytest.mark.asyncio
async def test_direct_provisioning_role_revocation_last_admin_and_cross_tenant_isolation() -> None:
    """Verify RBAC isolation, immediate role revocation, last-admin safeguard, and 404/403 boundaries."""
    reset_login_rate_limiter()
    settings = get_settings()
    admin_engine, admin_factory = create_engine_and_sessionmaker(settings.DATABASE_URL_MIGRATIONS)
    app_engine, app_factory = create_engine_and_sessionmaker(settings.DATABASE_URL)
    collection = f"test_p4_sec_{uuid4().hex[:8]}"
    qdrant = QdrantService(collection_name=collection)

    created_tenant_ids: list[UUID] = []
    created_user_ids: list[UUID] = []
    tag = uuid4().hex[:8]

    try:
        orchestrator = QueryOrchestrator(
            retrieval=RetrievalService(qdrant=qdrant, embedder=FakeEmbeddingService()),
            reranker=FakeRerankingService(),
            sem_verifier=FakeSemanticVerifier(),
        )
        app = create_app()
        app.dependency_overrides[get_orchestrator] = lambda: orchestrator

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            # 1. Create two isolated companies
            r_a = await client.post(
                "/api/v1/auth/register-company",
                json={
                    "full_name": "Org A Admin",
                    "email": f"admin-a-{tag}@orga.test",
                    "password": "OrgAPassword123!",
                    "company_name": f"Org A {tag}",
                },
            )
            assert r_a.status_code == 201
            a_token = r_a.json()["access_token"]
            a_tid = UUID(r_a.json()["active_tenant"]["tenant_id"])
            a_admin_uid = UUID(r_a.json()["user"]["id"])
            created_tenant_ids.append(a_tid)
            created_user_ids.append(a_admin_uid)

            r_b = await client.post(
                "/api/v1/auth/register-company",
                json={
                    "full_name": "Org B Admin",
                    "email": f"admin-b-{tag}@orgb.test",
                    "password": "OrgBPassword123!",
                    "company_name": f"Org B {tag}",
                },
            )
            assert r_b.status_code == 201
            b_token = r_b.json()["access_token"]
            b_tid = UUID(r_b.json()["active_tenant"]["tenant_id"])
            b_admin_uid = UUID(r_b.json()["user"]["id"])
            created_tenant_ids.append(b_tid)
            created_user_ids.append(b_admin_uid)

            # Seed an HR-restricted document in Org A
            hr_doc_id = await seed_indexed_doc(
                admin_factory,
                qdrant,
                tenant_id=a_tid,
                owner_id=a_admin_uid,
                title="OrgA_Compensation.pdf",
                pages=["Executive compensation bonuses are paid every December under policy COMP-88."],
                roles=["hr"],
            )

            # 2. Last-admin safeguard: Org A has 1 active admin -> cannot self-demote, suspend, or remove
            r_demote = await client.patch(
                f"/api/v1/tenants/{a_tid}/members/{a_admin_uid}",
                headers={"Authorization": f"Bearer {a_token}"},
                json={"is_tenant_admin": False},
            )
            assert r_demote.status_code == 400

            r_suspend_self = await client.patch(
                f"/api/v1/tenants/{a_tid}/members/{a_admin_uid}",
                headers={"Authorization": f"Bearer {a_token}"},
                json={"status": "suspended"},
            )
            assert r_suspend_self.status_code == 400

            r_remove_self = await client.delete(
                f"/api/v1/tenants/{a_tid}/members/{a_admin_uid}",
                headers={"Authorization": f"Bearer {a_token}"},
            )
            assert r_remove_self.status_code == 400

            # 3. Admin creates employee directly with temporary password & ['public'] only
            emp_email = f"emp-{tag}@orga.test"
            emp_pass = "TempPass123!"
            r_emp = await client.post(
                f"/api/v1/tenants/{a_tid}/members",
                headers={"Authorization": f"Bearer {a_token}"},
                json={
                    "full_name": "Jordan Employee",
                    "email": emp_email,
                    "temporary_password": emp_pass,
                    "roles": ["public"],
                    "is_tenant_admin": False,
                },
            )
            assert r_emp.status_code == 201
            emp_uid = UUID(r_emp.json()["user_id"])
            created_user_ids.append(emp_uid)

            # Duplicate member creation returns 409
            r_emp_dup = await client.post(
                f"/api/v1/tenants/{a_tid}/members",
                headers={"Authorization": f"Bearer {a_token}"},
                json={
                    "full_name": "Jordan Employee",
                    "email": emp_email,
                    "roles": ["public"],
                    "is_tenant_admin": False,
                },
            )
            assert r_emp_dup.status_code == 409

            # Employee logs in and activates Org A
            r_emp_login = await client.post(
                "/api/v1/auth/login",
                json={"email": emp_email, "password": emp_pass},
            )
            assert r_emp_login.status_code == 200
            r_emp_act = await client.post(
                f"/api/v1/tenants/{a_tid}/activate",
                headers={"Authorization": f"Bearer {r_emp_login.json()['access_token']}"},
            )
            assert r_emp_act.status_code == 200
            emp_token = r_emp_act.json()["access_token"]

            # 4. Non-admin member cannot call admin endpoints (403), but CAN read roles (200)
            assert (
                await client.get(
                    f"/api/v1/tenants/{a_tid}/roles",
                    headers={"Authorization": f"Bearer {emp_token}"},
                )
            ).status_code == 200

            for method, path, payload in [
                ("GET", f"/api/v1/tenants/{a_tid}", None),
                ("PATCH", f"/api/v1/tenants/{a_tid}", {"name": "Hacked"}),
                ("POST", f"/api/v1/tenants/{a_tid}/roles", {"role": "evil"}),
                ("DELETE", f"/api/v1/tenants/{a_tid}/roles/hr", None),
                ("GET", f"/api/v1/tenants/{a_tid}/members", None),
                ("POST", f"/api/v1/tenants/{a_tid}/members", {"full_name": "X", "email": "x@y.com", "temporary_password": "Password123!", "roles": ["public"]}),
                ("PATCH", f"/api/v1/tenants/{a_tid}/members/{emp_uid}", {"is_tenant_admin": True}),
                ("DELETE", f"/api/v1/tenants/{a_tid}/members/{a_admin_uid}", None),
                ("GET", f"/api/v1/tenants/{a_tid}/invites", None),
                ("POST", f"/api/v1/tenants/{a_tid}/invites", {"email": "inv@y.com", "roles": ["public"]}),
                ("GET", f"/api/v1/tenants/{a_tid}/audit-logs", None),
            ]:
                resp = await client.request(
                    method,
                    path,
                    headers={"Authorization": f"Bearer {emp_token}"},
                    json=payload,
                )
                assert resp.status_code == 403, f"Expected 403 for non-admin {method} {path}, got {resp.status_code}"

            # 5. Cross-tenant admin probing Org A endpoints with Org B's token gets uniform 404
            for method, path, payload in [
                ("GET", f"/api/v1/tenants/{a_tid}", None),
                ("PATCH", f"/api/v1/tenants/{a_tid}", {"name": "CrossTenant"}),
                ("GET", f"/api/v1/tenants/{a_tid}/roles", None),
                ("POST", f"/api/v1/tenants/{a_tid}/roles", {"role": "xrole"}),
                ("DELETE", f"/api/v1/tenants/{a_tid}/roles/hr", None),
                ("GET", f"/api/v1/tenants/{a_tid}/members", None),
                ("POST", f"/api/v1/tenants/{a_tid}/members", {"full_name": "X", "email": "x2@y.com", "temporary_password": "Password123!", "roles": ["public"]}),
                ("PATCH", f"/api/v1/tenants/{a_tid}/members/{emp_uid}", {"roles": ["hr", "public"]}),
                ("DELETE", f"/api/v1/tenants/{a_tid}/members/{emp_uid}", None),
                ("GET", f"/api/v1/tenants/{a_tid}/invites", None),
                ("POST", f"/api/v1/tenants/{a_tid}/invites", {"email": "xt@y.com", "roles": ["public"]}),
                ("DELETE", f"/api/v1/tenants/{a_tid}/invites/{uuid4()}", None),
                ("GET", f"/api/v1/tenants/{a_tid}/audit-logs", None),
            ]:
                resp = await client.request(
                    method,
                    path,
                    headers={"Authorization": f"Bearer {b_token}"},
                    json=payload,
                )
                assert resp.status_code == 404, f"Expected 404 for cross-tenant {method} {path}, got {resp.status_code}"

            # 6. Restricted employee blocked from HR doc until 'hr' role granted, then immediately blocked when revoked
            q_before = await client.post(
                "/api/v1/chat/query",
                headers={"Authorization": f"Bearer {emp_token}", "Accept": "application/json"},
                json={"query": "When are executive compensation bonuses paid under COMP-88?"},
            )
            assert q_before.status_code == 200
            assert q_before.json()["abstained"] is True
            assert (
                await client.get(
                    f"/api/v1/documents/{hr_doc_id}/page/1",
                    headers={"Authorization": f"Bearer {emp_token}"},
                )
            ).status_code == 404

            # Grant 'hr' role
            r_grant = await client.patch(
                f"/api/v1/tenants/{a_tid}/members/{emp_uid}",
                headers={"Authorization": f"Bearer {a_token}"},
                json={"roles": ["hr", "public"]},
            )
            assert r_grant.status_code == 200

            q_granted = await client.post(
                "/api/v1/chat/query",
                headers={"Authorization": f"Bearer {emp_token}", "Accept": "application/json"},
                json={"query": "When are executive compensation bonuses paid under COMP-88?"},
            )
            assert q_granted.status_code == 200
            assert q_granted.json()["abstained"] is False
            assert (
                await client.get(
                    f"/api/v1/documents/{hr_doc_id}/page/1",
                    headers={"Authorization": f"Bearer {emp_token}"},
                )
            ).status_code == 200

            # Revoke 'hr' role -> immediate abstention & 404 on page view (without re-login!)
            r_revoke_role = await client.patch(
                f"/api/v1/tenants/{a_tid}/members/{emp_uid}",
                headers={"Authorization": f"Bearer {a_token}"},
                json={"roles": ["public"]},
            )
            assert r_revoke_role.status_code == 200

            q_revoked = await client.post(
                "/api/v1/chat/query",
                headers={"Authorization": f"Bearer {emp_token}", "Accept": "application/json"},
                json={"query": "When are executive compensation bonuses paid under COMP-88?"},
            )
            assert q_revoked.status_code == 200
            assert q_revoked.json()["abstained"] is True
            assert (
                await client.get(
                    f"/api/v1/documents/{hr_doc_id}/page/1",
                    headers={"Authorization": f"Bearer {emp_token}"},
                )
            ).status_code == 404

            # Suspend employee -> immediate 403 on chat/documents
            r_susp = await client.patch(
                f"/api/v1/tenants/{a_tid}/members/{emp_uid}",
                headers={"Authorization": f"Bearer {a_token}"},
                json={"status": "suspended"},
            )
            assert r_susp.status_code == 200
            assert (
                await client.post(
                    "/api/v1/chat/query",
                    headers={"Authorization": f"Bearer {emp_token}", "Accept": "application/json"},
                    json={"query": "Hello"},
                )
            ).status_code == 403

            # 7. RLS check on tenant_invites via non-superuser vaultrag_app
            raw_tok = generate_invite_token()
            tok_hash = hash_invite_token(raw_tok)
            async with admin_factory() as session, session.begin():
                session.add(
                    TenantInvite(
                        tenant_id=a_tid,
                        email=f"rls-inv-{tag}@orga.test",
                        roles=["public"],
                        is_tenant_admin=False,
                        token_hash=tok_hash,
                        invited_by_user_id=a_admin_uid,
                        status="pending",
                        expires_at=datetime.now(UTC) + timedelta(days=1),
                    )
                )

            # Without context -> 0 rows
            async with app_factory() as session, session.begin():
                invs = (await session.execute(select(TenantInvite))).scalars().all()
                assert invs == []

            # With Org B tenant context -> 0 rows for Org A invite
            async with app_factory() as session, session.begin():
                await set_tenant_context(session, str(b_tid))
                invs = (await session.execute(select(TenantInvite))).scalars().all()
                assert all(i.tenant_id == b_tid for i in invs)

            # With invite token hash context -> finds exact invite
            async with app_factory() as session, session.begin():
                await set_invite_token_context(session, tok_hash)
                inv = (
                    await session.execute(
                        select(TenantInvite).where(TenantInvite.token_hash == tok_hash)
                    )
                ).scalar_one_or_none()
                assert inv is not None
                assert inv.tenant_id == a_tid
    finally:
        if await qdrant.client.collection_exists(collection):
            await qdrant.client.delete_collection(collection)
        await qdrant.close()
        async with admin_factory() as session, session.begin():
            for tid in created_tenant_ids:
                await session.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tid})
            for uid in created_user_ids:
                await session.execute(text("DELETE FROM users WHERE id = :u"), {"u": uid})
        await admin_engine.dispose()
        await app_engine.dispose()
