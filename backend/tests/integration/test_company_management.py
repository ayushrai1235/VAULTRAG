from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from app.api.v1.auth import reset_login_rate_limiter
from app.api.v1.chat import get_orchestrator
from app.core.config import get_settings
from app.core.database import create_engine_and_sessionmaker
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
async def test_company_signup_isolation_invites_roles_and_audit_logs() -> None:
    """End-to-end Phase 4 company signup, invite onboarding, roles, password change & audit logs."""
    reset_login_rate_limiter()
    settings = get_settings()
    admin_engine, admin_factory = create_engine_and_sessionmaker(settings.DATABASE_URL_MIGRATIONS)
    collection = f"test_p4_co_{uuid4().hex[:8]}"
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
            # 1. Register Company A (Alpha Corp)
            alpha_email = f"founder-a-{tag}@alpha.test"
            r_alpha = await client.post(
                "/api/v1/auth/register-company",
                json={
                    "full_name": "Alice Founder",
                    "email": alpha_email,
                    "password": "AlphaPassword123!",
                    "company_name": f"Alpha Corp {tag}",
                },
            )
            assert r_alpha.status_code == 201, r_alpha.text
            alpha_body = r_alpha.json()
            alpha_token = alpha_body["access_token"]
            alpha_tid = UUID(alpha_body["active_tenant"]["tenant_id"])
            alpha_uid = UUID(alpha_body["user"]["id"])
            created_tenant_ids.append(alpha_tid)
            created_user_ids.append(alpha_uid)
            assert alpha_body["active_tenant"]["is_admin"] is True
            assert "admin" in alpha_body["active_tenant"]["roles"]
            assert "public" in alpha_body["active_tenant"]["roles"]

            # 2. Register Company B (Beta Corp)
            beta_email = f"founder-b-{tag}@beta.test"
            r_beta = await client.post(
                "/api/v1/auth/register-company",
                json={
                    "full_name": "Bob Founder",
                    "email": beta_email,
                    "password": "BetaPassword123!",
                    "company_name": f"Beta Corp {tag}",
                    "company_slug": f"beta-{tag}",
                },
            )
            assert r_beta.status_code == 201, r_beta.text
            beta_body = r_beta.json()
            beta_tid = UUID(beta_body["active_tenant"]["tenant_id"])
            beta_uid = UUID(beta_body["user"]["id"])
            created_tenant_ids.append(beta_tid)
            created_user_ids.append(beta_uid)

            # Seed an indexed document in Beta Corp
            beta_doc_id = await seed_indexed_doc(
                admin_factory,
                qdrant,
                tenant_id=beta_tid,
                owner_id=beta_uid,
                title="Beta_Blueprint.pdf",
                pages=["Beta Reactor BTX-99 operates at 420 Kelvin safely."],
                roles=["public"],
            )

            # Alpha logs in, activates Alpha, and cannot query or view Beta's doc
            r_login = await client.post(
                "/api/v1/auth/login",
                json={"email": alpha_email, "password": "AlphaPassword123!"},
            )
            assert r_login.status_code == 200
            r_act = await client.post(
                f"/api/v1/tenants/{alpha_tid}/activate",
                headers={"Authorization": f"Bearer {r_login.json()['access_token']}"},
            )
            assert r_act.status_code == 200
            alpha_scoped = r_act.json()["access_token"]

            r_q = await client.post(
                "/api/v1/chat/query",
                headers={"Authorization": f"Bearer {alpha_scoped}", "Accept": "application/json"},
                json={"query": "What temperature does Beta Reactor BTX-99 operate at?"},
            )
            assert r_q.status_code == 200
            assert r_q.json()["abstained"] is True

            r_page = await client.get(
                f"/api/v1/documents/{beta_doc_id}/page/1",
                headers={"Authorization": f"Bearer {alpha_scoped}"},
            )
            assert r_page.status_code == 404

            # 3. Alpha admin adds custom role 'legal', updates company name, checks counts
            r_add_role = await client.post(
                f"/api/v1/tenants/{alpha_tid}/roles",
                headers={"Authorization": f"Bearer {alpha_token}"},
                json={"role": "legal"},
            )
            assert r_add_role.status_code == 201
            assert "legal" in r_add_role.json()["available_roles"]

            # Reserved role deletion rejected
            r_del_pub = await client.delete(
                f"/api/v1/tenants/{alpha_tid}/roles/public",
                headers={"Authorization": f"Bearer {alpha_token}"},
            )
            assert r_del_pub.status_code == 400

            r_patch_co = await client.patch(
                f"/api/v1/tenants/{alpha_tid}",
                headers={"Authorization": f"Bearer {alpha_token}"},
                json={"name": f"Alpha Holdings {tag}"},
            )
            assert r_patch_co.status_code == 200
            assert r_patch_co.json()["name"] == f"Alpha Holdings {tag}"
            assert r_patch_co.json()["member_count"] == 1

            # 4. Standalone user signup -> 0 memberships -> cannot access Alpha or Beta
            solo_email = f"solo-{tag}@user.test"
            r_solo = await client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Solo User",
                    "email": solo_email,
                    "password": "SoloPassword123!",
                },
            )
            assert r_solo.status_code == 201
            solo_body = r_solo.json()
            solo_token = solo_body["access_token"]
            solo_uid = UUID(solo_body["user"]["id"])
            created_user_ids.append(solo_uid)
            assert solo_body["memberships"] == []
            assert solo_body["active_tenant"] is None

            # Solo user cannot activate Alpha or Beta
            assert (
                await client.post(
                    f"/api/v1/tenants/{alpha_tid}/activate",
                    headers={"Authorization": f"Bearer {solo_token}"},
                )
            ).status_code == 404
            assert (
                await client.get(
                    "/api/v1/documents",
                    headers={"Authorization": f"Bearer {solo_token}"},
                )
            ).status_code == 403

            # 5. Alpha admin creates invite with ['legal', 'public'] -> solo accepts via /accept-invite
            r_inv = await client.post(
                f"/api/v1/tenants/{alpha_tid}/invites",
                headers={"Authorization": f"Bearer {alpha_token}"},
                json={"email": solo_email, "roles": ["legal", "public"], "is_tenant_admin": False},
            )
            assert r_inv.status_code == 201
            inv_data = r_inv.json()
            raw_invite_token = inv_data["invite_token"]
            assert inv_data["invite_path"] == f"/invite?token={raw_invite_token}"

            r_acc = await client.post(
                "/api/v1/auth/accept-invite",
                headers={"Authorization": f"Bearer {solo_token}"},
                json={"token": raw_invite_token},
            )
            assert r_acc.status_code == 200
            acc_body = r_acc.json()
            assert acc_body["active_tenant"]["tenant_id"] == str(alpha_tid)
            assert acc_body["active_tenant"]["roles"] == ["legal", "public"]
            assert acc_body["active_tenant"]["is_admin"] is False

            # Re-using accepted invite must fail cleanly with 400
            r_reuse = await client.post(
                "/api/v1/auth/accept-invite",
                json={
                    "token": raw_invite_token,
                    "full_name": "Someone Else",
                    "password": "Password123!",
                },
            )
            assert r_reuse.status_code == 400

            # 6. Register brand-new user directly with invite_token via /register
            inv2_email = f"inv2-{tag}@alpha.test"
            r_inv2 = await client.post(
                f"/api/v1/tenants/{alpha_tid}/invites",
                headers={"Authorization": f"Bearer {alpha_token}"},
                json={"email": inv2_email, "roles": ["hr", "public"], "is_tenant_admin": False},
            )
            assert r_inv2.status_code == 201
            r_reg_inv = await client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "HR Invitee",
                    "email": inv2_email,
                    "password": "InvitePassword123!",
                    "invite_token": r_inv2.json()["invite_token"],
                },
            )
            assert r_reg_inv.status_code == 201
            reg_inv_body = r_reg_inv.json()
            created_user_ids.append(UUID(reg_inv_body["user"]["id"]))
            assert reg_inv_body["active_tenant"]["tenant_id"] == str(alpha_tid)
            assert reg_inv_body["active_tenant"]["roles"] == ["hr", "public"]

            # 7. Revoked & expired invites are rejected
            r_inv3 = await client.post(
                f"/api/v1/tenants/{alpha_tid}/invites",
                headers={"Authorization": f"Bearer {alpha_token}"},
                json={"email": f"rev-{tag}@alpha.test", "roles": ["public"]},
            )
            inv3_id = r_inv3.json()["id"]
            inv3_tok = r_inv3.json()["invite_token"]
            assert (
                await client.delete(
                    f"/api/v1/tenants/{alpha_tid}/invites/{inv3_id}",
                    headers={"Authorization": f"Bearer {alpha_token}"},
                )
            ).status_code == 200
            assert (
                await client.post(
                    "/api/v1/auth/accept-invite",
                    json={"token": inv3_tok, "full_name": "Revoked", "password": "Password123!"},
                )
            ).status_code == 400

            # Force an invite to expire and verify rejection
            r_inv4 = await client.post(
                f"/api/v1/tenants/{alpha_tid}/invites",
                headers={"Authorization": f"Bearer {alpha_token}"},
                json={"email": f"exp-{tag}@alpha.test", "roles": ["public"]},
            )
            inv4_id = UUID(r_inv4.json()["id"])
            inv4_tok = r_inv4.json()["invite_token"]
            async with admin_factory() as session, session.begin():
                inv_row = (
                    await session.execute(select(TenantInvite).where(TenantInvite.id == inv4_id))
                ).scalar_one()
                inv_row.expires_at = datetime.now(UTC) - timedelta(hours=1)
            assert (
                await client.post(
                    "/api/v1/auth/accept-invite",
                    json={"token": inv4_tok, "full_name": "Expired", "password": "Password123!"},
                )
            ).status_code == 400

            # 8. Delete custom role 'legal' and verify it is stripped from Solo User's membership
            r_del_legal = await client.delete(
                f"/api/v1/tenants/{alpha_tid}/roles/legal",
                headers={"Authorization": f"Bearer {alpha_token}"},
            )
            assert r_del_legal.status_code == 200
            assert "legal" not in r_del_legal.json()["available_roles"]

            r_members = await client.get(
                f"/api/v1/tenants/{alpha_tid}/members",
                headers={"Authorization": f"Bearer {alpha_token}"},
            )
            assert r_members.status_code == 200
            solo_member = next(m for m in r_members.json() if m["user_id"] == str(solo_uid))
            assert "legal" not in solo_member["roles"]
            assert "public" in solo_member["roles"]

            # 9. Authenticated user creates an additional company via POST /tenants
            r_extra_co = await client.post(
                "/api/v1/tenants",
                headers={"Authorization": f"Bearer {alpha_token}"},
                json={"name": f"Gamma Subsidiary {tag}"},
            )
            assert r_extra_co.status_code == 201
            gamma_tid = UUID(r_extra_co.json()["active_tenant"]["tenant_id"])
            created_tenant_ids.append(gamma_tid)
            assert r_extra_co.json()["active_tenant"]["is_admin"] is True

            # 10. Change password and verify login works with new password
            r_cp = await client.post(
                "/api/v1/auth/change-password",
                headers={"Authorization": f"Bearer {alpha_token}"},
                json={
                    "current_password": "AlphaPassword123!",
                    "new_password": "NewAlphaPassword456!",
                },
            )
            assert r_cp.status_code == 200

            reset_login_rate_limiter()
            assert (
                await client.post(
                    "/api/v1/auth/login",
                    json={"email": alpha_email, "password": "AlphaPassword123!"},
                )
            ).status_code == 401
            assert (
                await client.post(
                    "/api/v1/auth/login",
                    json={"email": alpha_email, "password": "NewAlphaPassword456!"},
                )
            ).status_code == 200

            # 11. Audit logs populated & filterable for Alpha
            r_audit = await client.get(
                f"/api/v1/tenants/{alpha_tid}/audit-logs?action=company_created",
                headers={"Authorization": f"Bearer {alpha_token}"},
            )
            assert r_audit.status_code == 200
            audit_data = r_audit.json()
            assert audit_data["total"] >= 1
            assert audit_data["items"][0]["action"] == "company_created"
            assert audit_data["items"][0]["actor_email"] == alpha_email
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
