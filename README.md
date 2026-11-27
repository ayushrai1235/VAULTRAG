# VaultRAG

Multi-tenant verifiable knowledge assistant built around PostgreSQL authoritative authorization, hybrid Qdrant retrieval, calibrated reranking, and two-stage claim verification.

## Phase 1 Quickstart

```bash
# 1. Start PostgreSQL 16 (with vaultrag_app role), Qdrant, and Redis
cd infra && docker compose up -d

# 2. Run Alembic migrations as superuser
cd ../backend
alembic upgrade head

# 3. Run unit, security, and integration tests
pytest
```
