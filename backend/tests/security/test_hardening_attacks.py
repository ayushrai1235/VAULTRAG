from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.api.deps import get_current_user
from app.api.v1.auth import reset_login_rate_limiter
from app.api.v1.chat import get_orchestrator
from app.core.config import Settings, get_settings
from app.core.database import create_engine_and_sessionmaker
from app.core.exceptions import register_exception_handlers
from app.main import create_app
from app.schemas.auth import AuthenticatedUser
from app.services.orchestrator import QueryOrchestrator
from app.services.qdrant_client import QdrantService
from app.services.retrieval import RetrievalService
from app.services.storage import read_document_bytes, save_document_bytes
from tests.integration.helpers import (
    FakeEmbeddingService,
    FakeRerankingService,
    FakeSemanticVerifier,
    seed_tenant_and_users,
)


@pytest.mark.asyncio
async def test_sql_injection_payloads_safely_rejected_or_neutralized() -> None:
    """SQLi payloads across auth, documents filter, chat query, and UUID paths never execute."""
    reset_login_rate_limiter()
    settings = get_settings()
    admin_engine, admin_factory = create_engine_and_sessionmaker(settings.DATABASE_URL_MIGRATIONS)
    seeded = await seed_tenant_and_users(admin_factory)
    tid, admin_id = seeded["tenant_id"], seeded["admin_id"]

    try:
        app = create_app()
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            user_id=admin_id, email="admin@test.local", is_platform_operator=False, active_tenant_id=tid
        )
        collection = f"test_sqli_{uuid4().hex[:8]}"
        qdrant = QdrantService(collection_name=collection)
        await qdrant.ensure_collection()
        app.dependency_overrides[get_orchestrator] = lambda: QueryOrchestrator(
            retrieval=RetrievalService(qdrant=qdrant, embedder=FakeEmbeddingService()),
            reranker=FakeRerankingService(),
            sem_verifier=FakeSemanticVerifier(),
        )

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            sqli_payloads = [
                "' OR '1'='1",
                '"; DROP TABLE users; --',
                "admin@acme.demo' UNION SELECT * FROM users --",
            ]
            for payload in sqli_payloads:
                reset_login_rate_limiter()
                r_login = await client.post(
                    "/api/v1/auth/login",
                    json={"email": payload, "password": "Password123!"},
                )
                assert r_login.status_code == 401

                r_docs = await client.get("/api/v1/documents", params={"status": payload})
                assert r_docs.status_code == 200
                assert r_docs.json()["items"] == []

                r_chat = await client.post(
                    "/api/v1/chat/query",
                    headers={"Accept": "application/json"},
                    json={"query": payload},
                )
                assert r_chat.status_code == 200
                assert r_chat.json()["abstained"] is True

            # UUID path parameters reject SQLi cleanly with 422 (no raw SQL execution)
            assert (await client.get("/api/v1/documents/' OR 1=1--/page/1")).status_code == 422
            assert (await client.get("/api/v1/tenants/'; DROP TABLE tenants;--/members")).status_code == 422
    finally:
        if await qdrant.client.collection_exists(collection):
            await qdrant.client.delete_collection(collection)
        await qdrant.close()
        async with admin_factory() as session, session.begin():
            await session.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tid})
            await session.execute(
                text("DELETE FROM users WHERE id IN (:u1, :u2, :u3)"),
                {"u1": seeded["admin_id"], "u2": seeded["hr_id"], "u3": seeded["public_id"]},
            )
        await admin_engine.dispose()


def test_path_traversal_blocked_in_storage_helpers(tmp_path, env_override) -> None:
    """Filenames with traversal segments stay inside storage root; outside reads raise ValueError."""
    env_override["STORAGE_DIR"] = str(tmp_path / "storage")
    get_settings.cache_clear()

    tid = uuid4()
    did = uuid4()
    root = Path(get_settings().STORAGE_DIR).resolve()

    for bad_name in ("../../.env", "..\\..\\secret.txt", "%2e%2e%2f.env", "../../etc/passwd"):
        saved = Path(save_document_bytes(tid, did, 1, bad_name, b"safe-bytes")).resolve()
        assert saved.is_relative_to(root)
        assert saved.parent == (root / str(tid) / str(did) / "v1").resolve()

    outside_file = tmp_path / "outside.txt"
    outside_file.write_text("SECRET", encoding="utf-8")
    with pytest.raises(ValueError, match="storage root"):
        read_document_bytes(str(outside_file))
    with pytest.raises(ValueError, match="storage root"):
        read_document_bytes(str(root / ".." / "outside.txt"))


@pytest.mark.asyncio
async def test_mass_assignment_and_upload_and_query_dos_guards(env_override) -> None:
    """Extra fields (mass assignment), oversized uploads, oversized queries, and rate limits are blocked."""
    reset_login_rate_limiter()
    settings = get_settings()
    admin_engine, admin_factory = create_engine_and_sessionmaker(settings.DATABASE_URL_MIGRATIONS)
    seeded = await seed_tenant_and_users(admin_factory)
    tid, admin_id = seeded["tenant_id"], seeded["admin_id"]

    try:
        app = create_app()
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
            user_id=admin_id, email="admin@test.local", is_platform_operator=False, active_tenant_id=tid
        )

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            # 1. Mass assignment blocked via ConfigDict(extra="forbid")
            r_ma_reg = await client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Attacker",
                    "email": f"ma-{uuid4().hex[:6]}@evil.test",
                    "password": "Password123!",
                    "is_tenant_admin": True,
                    "roles": ["admin"],
                },
            )
            assert r_ma_reg.status_code == 422

            r_ma_co = await client.post(
                "/api/v1/auth/register-company",
                json={
                    "full_name": "Attacker",
                    "email": f"maco-{uuid4().hex[:6]}@evil.test",
                    "password": "Password123!",
                    "company_name": "Evil Co",
                    "is_platform_operator": True,
                },
            )
            assert r_ma_co.status_code == 422

            r_ma_query = await client.post(
                "/api/v1/chat/query",
                headers={"Accept": "application/json"},
                json={"query": "hello", "tenant_id": str(uuid4())},
            )
            assert r_ma_query.status_code == 422

            # 2. Oversized query (> 2000 chars) rejected
            r_big_q = await client.post(
                "/api/v1/chat/query",
                headers={"Accept": "application/json"},
                json={"query": "A" * 2001},
            )
            assert r_big_q.status_code == 422

            # 3. Streaming upload size cap (1 MB MAX_UPLOAD_SIZE_MB override)
            env_override["MAX_UPLOAD_SIZE_MB"] = "1"
            get_settings.cache_clear()
            oversized_pdf = b"%PDF-1.4\n" + (b"0" * (1024 * 1024 + 256))
            with patch("app.api.v1.documents.enqueue_ingestion_job", new=AsyncMock()):
                r_big_up = await client.post(
                    "/api/v1/documents/upload",
                    headers={"Idempotency-Key": f"big-{uuid4().hex}"},
                    files={"file": ("../../.env.pdf", BytesIO(oversized_pdf), "application/pdf")},
                )
            assert r_big_up.status_code == 413
            assert r_big_up.json()["code"] == "ERR_FILE_TOO_LARGE"

            # 4. Login rate limit (5 attempts / min -> 6th returns 429)
            reset_login_rate_limiter()
            for _ in range(5):
                r = await client.post(
                    "/api/v1/auth/login",
                    json={"email": "nonexistent@example.com", "password": "WrongPassword123!"},
                )
                assert r.status_code == 401
            r_429 = await client.post(
                "/api/v1/auth/login",
                json={"email": "nonexistent@example.com", "password": "WrongPassword123!"},
            )
            assert r_429.status_code == 429
    finally:
        async with admin_factory() as session, session.begin():
            await session.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tid})
            await session.execute(
                text("DELETE FROM users WHERE id IN (:u1, :u2, :u3)"),
                {"u1": seeded["admin_id"], "u2": seeded["hr_id"], "u3": seeded["public_id"]},
            )
        await admin_engine.dispose()


@pytest.mark.asyncio
async def test_refresh_token_rotation_replay_revocation_and_csrf_defense(env_override) -> None:
    """Replaying a rotated refresh token revokes the entire family; CSRF bad Origin returns 403."""
    reset_login_rate_limiter()
    settings = get_settings()
    admin_engine, admin_factory = create_engine_and_sessionmaker(settings.DATABASE_URL_MIGRATIONS)
    tag = uuid4().hex[:8]
    created_tid: UUID | None = None
    created_uid: UUID | None = None

    try:
        app = create_app()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            r_reg = await client.post(
                "/api/v1/auth/register-company",
                json={
                    "full_name": "Token Tester",
                    "email": f"tok-{tag}@hardening.test",
                    "password": "StrongPassword123!",
                    "company_name": f"Hardening Co {tag}",
                },
            )
            assert r_reg.status_code == 201
            created_tid = UUID(r_reg.json()["active_tenant"]["tenant_id"])
            created_uid = UUID(r_reg.json()["user"]["id"])
            token_1 = r_reg.cookies.get("refresh_token")
            assert token_1

            # 1. CSRF check: cross-site Origin rejected with 403
            r_csrf = await client.post(
                "/api/v1/auth/refresh",
                headers={"Origin": "https://attacker.example"},
                cookies={"refresh_token": token_1},
            )
            assert r_csrf.status_code == 403

            r_csrf_logout = await client.post(
                "/api/v1/auth/logout",
                headers={"Referer": "https://attacker.example/exploit.html"},
            )
            assert r_csrf_logout.status_code == 403

            # 2. Valid Origin rotates token_1 -> token_2
            r_rot = await client.post(
                "/api/v1/auth/refresh",
                headers={"Origin": "http://localhost:3000"},
                cookies={"refresh_token": token_1},
            )
            assert r_rot.status_code == 200
            token_2 = r_rot.cookies.get("refresh_token")
            assert token_2 and token_2 != token_1

            # 3. Replay attack with stale token_1 -> 401 AND revokes entire family (so token_2 fails too!)
            r_replay = await client.post(
                "/api/v1/auth/refresh",
                headers={"Origin": "http://localhost:3000"},
                cookies={"refresh_token": token_1},
            )
            assert r_replay.status_code == 401

            r_after_replay = await client.post(
                "/api/v1/auth/refresh",
                headers={"Origin": "http://localhost:3000"},
                cookies={"refresh_token": token_2},
            )
            assert r_after_replay.status_code == 401

            # 4. Login again -> logout revokes new family immediately
            reset_login_rate_limiter()
            r_login = await client.post(
                "/api/v1/auth/login",
                json={"email": f"tok-{tag}@hardening.test", "password": "StrongPassword123!"},
            )
            assert r_login.status_code == 200
            token_3 = r_login.cookies.get("refresh_token")
            assert token_3

            r_logout = await client.post(
                "/api/v1/auth/logout",
                headers={"Origin": "http://localhost:3000"},
                cookies={"refresh_token": token_3},
            )
            assert r_logout.status_code == 200

            r_post_logout = await client.post(
                "/api/v1/auth/refresh",
                headers={"Origin": "http://localhost:3000"},
                cookies={"refresh_token": token_3},
            )
            assert r_post_logout.status_code == 401

            # 5. Production mode rejects missing Origin/Referer on /auth/refresh
            env_override["APP_ENV"] = "production"
            env_override["JWT_SECRET_KEY"] = "prod-test-signing-key-9f8e7d6c5b4a3210"
            get_settings.cache_clear()
            prod_app = create_app()
            async with AsyncClient(transport=ASGITransport(app=prod_app), base_url="http://testserver") as prod_client:
                r_no_origin = await prod_client.post(
                    "/api/v1/auth/refresh",
                    cookies={"refresh_token": token_3},
                )
                assert r_no_origin.status_code == 403
    finally:
        async with admin_factory() as session, session.begin():
            if created_tid:
                await session.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": created_tid})
            if created_uid:
                await session.execute(text("DELETE FROM users WHERE id = :u"), {"u": created_uid})
        await admin_engine.dispose()


@pytest.mark.asyncio
async def test_security_headers_production_secret_guard_and_error_redaction(env_override) -> None:
    """Verify security headers, weak production secret rejection, and sanitized 500 errors."""
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        r_cfg = await client.get("/api/v1/auth/config")
        assert r_cfg.status_code == 200
        assert r_cfg.headers["x-content-type-options"] == "nosniff"
        assert r_cfg.headers["x-frame-options"] == "DENY"
        assert r_cfg.headers["referrer-policy"] == "no-referrer"
        assert "camera=()" in r_cfg.headers["permissions-policy"]
        assert r_cfg.headers["cache-control"] == "no-store"

    # Production secret guard rejects weak/default secrets and wildcard FRONTEND_URL
    env_override["APP_ENV"] = "production"
    env_override["JWT_SECRET_KEY"] = "dev-only-insecure-secret-do-not-use-in-prod-32chars"
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
        Settings()

    env_override["JWT_SECRET_KEY"] = "short"
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
        Settings()

    env_override["JWT_SECRET_KEY"] = "prod-test-signing-key-9f8e7d6c5b4a3210"
    env_override["FRONTEND_URL"] = "*"
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="FRONTEND_URL"):
        Settings()

    # Valid production settings include Strict-Transport-Security
    env_override["FRONTEND_URL"] = "https://app.vaultrag.example"
    get_settings.cache_clear()
    prod_app = create_app()
    async with AsyncClient(transport=ASGITransport(app=prod_app), base_url="http://testserver") as prod_client:
        r_health = await prod_client.get("/health")
        assert r_health.status_code == 200
        assert "max-age=31536000" in r_health.headers["strict-transport-security"]

    # Unhandled exception handler returns sanitized trace_id without leaking internals
    boom_app = FastAPI()
    register_exception_handlers(boom_app)

    @boom_app.get("/boom")
    async def _boom() -> dict[str, str]:
        raise RuntimeError("SELECT * FROM users WHERE password_hash='leak' on pg-internal:5432")

    async with AsyncClient(
        transport=ASGITransport(app=boom_app, raise_app_exceptions=False),
        base_url="http://testserver",
    ) as boom_client:
        r_err = await boom_client.get("/boom")
    assert r_err.status_code == 500
    body = r_err.json()
    assert body["code"] == "INTERNAL_ERROR"
    assert body["trace_id"]
    assert "password_hash" not in str(body)
    assert "pg-internal" not in str(body)
