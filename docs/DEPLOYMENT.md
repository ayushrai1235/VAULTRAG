# VaultRAG Production Deployment Guide

## 1. Mandatory Security Configuration

Set the following environment variables in production:

- `APP_ENV=production` — Completely unregisters `/api/v1/auth/demo-switch`, disables Swagger/ReDoc (`/docs`, `/redoc`), enforces `Secure` on the `httpOnly` `refresh_token` cookie, and rejects client `pipeline_mode` overrides.
- `JWT_SECRET_KEY` — Generate at least 32 random bytes (`openssl rand -hex 32`).
- `FRONTEND_URL` — Exact HTTPS origin of the Next.js app (required for CORS `allow_credentials=True`).

---

## 2. PostgreSQL Roles & RLS Separation

VaultRAG enforces Row-Level Security (`ENABLE` + `FORCE ROW LEVEL SECURITY`) on all tenant-scoped tables.

1. **Superuser / Owner (`DATABASE_URL_MIGRATIONS`):** Used **only** by `alembic upgrade head` during deploy.
2. **Runtime Role (`DATABASE_URL`):** Must connect as the non-superuser `vaultrag_app` role (`NOSUPERUSER NOCREATEDB NOCREATEROLE`).

Create the runtime role if provisioning an external managed PostgreSQL instance:

```sql
CREATE ROLE vaultrag_app WITH LOGIN PASSWORD '<STRONG_PASSWORD>'
    NOSUPERUSER NOCREATEDB NOCREATEROLE;
GRANT CONNECT ON DATABASE vaultrag TO vaultrag_app;
GRANT USAGE ON SCHEMA public TO vaultrag_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO vaultrag_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO vaultrag_app;
```

---

## 3. Process Topology

Run three decoupled processes so heavy model weights remain isolated:

1. **FastAPI API (`uvicorn app.main:app`):** Lazy-loads query embeddings, reranker, and semantic verifier. Never loads document parsers.
2. **Arq Ingestion & Reconciliation Worker (`arq app.workers.settings.WorkerSettings`):** Lazy-loads chunk embeddings only. Runs `reconcile` every 5 minutes per tenant (`set_config('app.current_tenant_id', tid, true)`).
3. **Next.js Frontend (`next start`):** Serves the UI with strict `rehype-sanitize` allowlists and `fetch()`-based SSE streaming.

---

## 4. Pre-Release Verification

Before promoting any release, verify all 5 hard gates from PRD §8:
1. Zero unauthorized exposures / indirect injections (`pytest tests/security/`).
2. `APP_ENV=production` returns `404` on `/api/v1/auth/demo-switch`.
3. DB failure/timeout returns `503 AUTHZ_UNAVAILABLE` with zero fallback retrieval.
4. Blue-green reindex & deletion leave zero stale vectors in Qdrant.
5. Independent smoke evaluation passes (`python -m evals.runner --dataset ci_smoke_v1 --fail-on-security`).
