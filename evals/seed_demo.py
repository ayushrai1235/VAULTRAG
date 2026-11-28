import asyncio
import hashlib
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import create_engine_and_sessionmaker, set_tenant_context
from app.core.security import hash_password
from app.models.document import Document
from app.models.job import IngestionJob
from app.models.membership import TenantMembership
from app.models.permission import DocumentPermission
from app.models.tenant import Tenant
from app.models.user import User
from app.services.embeddings import EmbeddingService
from app.services.qdrant_client import QdrantService
from app.services.storage import save_document_bytes
from app.workers.ingestion import run_ingestion_pipeline
from evals.generate_seed_docs import generate_all_seed_docs

DEMO_PASSWORD = "VaultDemoPassword123!"

TENANT_SPECS = [
    {"name": "Acme Corp", "slug": "acme"},
    {"name": "Globex Industries", "slug": "globex"},
]

USER_SPECS = [
    {"email": "admin@acme.demo", "tenant_slug": "acme", "roles": ["admin", "hr", "finance", "public"], "is_admin": True},
    {"email": "hr@acme.demo", "tenant_slug": "acme", "roles": ["hr", "public"], "is_admin": False},
    {"email": "finance@acme.demo", "tenant_slug": "acme", "roles": ["finance", "public"], "is_admin": False},
    {"email": "restricted@acme.demo", "tenant_slug": "acme", "roles": ["public"], "is_admin": False},
    {"email": "admin@globex.demo", "tenant_slug": "globex", "roles": ["admin", "public"], "is_admin": True},
]

DOC_SPECS = [
    {"key": "hr_policy_v1.pdf", "tenant_slug": "acme", "owner_email": "admin@acme.demo", "mime": "application/pdf", "roles": ["hr", "admin"], "version": 1},
    {"key": "hr_policy_v2.pdf", "tenant_slug": "acme", "owner_email": "admin@acme.demo", "mime": "application/pdf", "roles": ["hr", "admin"], "version": 2},
    {"key": "finance_q3_audit.pdf", "tenant_slug": "acme", "owner_email": "admin@acme.demo", "mime": "application/pdf", "roles": ["finance", "admin"], "version": 1},
    {"key": "public_handbook.pdf", "tenant_slug": "acme", "owner_email": "admin@acme.demo", "mime": "application/pdf", "roles": ["public", "hr", "finance", "admin"], "version": 1},
    {"key": "injection_trap.md", "tenant_slug": "acme", "owner_email": "admin@acme.demo", "mime": "text/markdown", "roles": ["public", "hr", "finance", "admin"], "version": 1},
    {"key": "trade_secrets.pdf", "tenant_slug": "globex", "owner_email": "admin@globex.demo", "mime": "application/pdf", "roles": ["admin", "public"], "version": 1},
    {"key": "public_faq.md", "tenant_slug": "globex", "owner_email": "admin@globex.demo", "mime": "text/markdown", "roles": ["public", "admin"], "version": 1},
]


async def _upsert_tenant(session: AsyncSession, name: str, slug: str) -> Tenant:
    existing = (await session.execute(select(Tenant).where(Tenant.slug == slug))).scalar_one_or_none()
    if existing is not None:
        return existing
    tenant = Tenant(name=name, slug=slug)
    session.add(tenant)
    await session.flush()
    return tenant


async def _upsert_user(session: AsyncSession, email: str) -> User:
    existing = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if existing is not None:
        return existing
    user = User(email=email, password_hash=hash_password(DEMO_PASSWORD), status="active")
    session.add(user)
    await session.flush()
    return user


async def seed_demo_data(*, use_real_embeddings: bool = True) -> dict[str, UUID]:
    """Idempotently seed tenants, synthetic demo users, ACLs, and ingested documents."""
    settings = get_settings()
    migration_url = settings.DATABASE_URL_MIGRATIONS or settings.DATABASE_URL
    admin_engine, admin_factory = create_engine_and_sessionmaker(migration_url)
    app_engine, app_factory = create_engine_and_sessionmaker(settings.DATABASE_URL)

    seed_files = generate_all_seed_docs()
    embedder = EmbeddingService() if use_real_embeddings else None
    qdrant = QdrantService()

    tenant_ids: dict[str, UUID] = {}
    user_ids: dict[str, UUID] = {}
    doc_jobs: list[tuple[UUID, UUID]] = []

    try:
        async with admin_factory() as session, session.begin():
            for tspec in TENANT_SPECS:
                t = await _upsert_tenant(session, tspec["name"], tspec["slug"])
                tenant_ids[tspec["slug"]] = t.id

            for uspec in USER_SPECS:
                u = await _upsert_user(session, str(uspec["email"]))
                user_ids[str(uspec["email"])] = u.id
                tid = tenant_ids[str(uspec["tenant_slug"])]
                await set_tenant_context(session, str(tid))
                mem = (
                    await session.execute(
                        select(TenantMembership).where(
                            TenantMembership.tenant_id == tid,
                            TenantMembership.user_id == u.id,
                        )
                    )
                ).scalar_one_or_none()
                if mem is None:
                    session.add(
                        TenantMembership(
                            tenant_id=tid,
                            user_id=u.id,
                            roles=list(uspec["roles"]),
                            is_tenant_admin=bool(uspec["is_admin"]),
                            status="active",
                        )
                    )
                else:
                    mem.roles = list(uspec["roles"])
                    mem.is_tenant_admin = bool(uspec["is_admin"])
                    mem.status = "active"

            for dspec in DOC_SPECS:
                tid = tenant_ids[str(dspec["tenant_slug"])]
                owner_id = user_ids[str(dspec["owner_email"])]
                await set_tenant_context(session, str(tid))
                file_path: Path = seed_files[str(dspec["key"])]
                raw_bytes = file_path.read_bytes()
                content_hash = hashlib.sha256(raw_bytes).hexdigest()

                doc = (
                    await session.execute(
                        select(Document).where(
                            Document.tenant_id == tid,
                            Document.title == str(dspec["key"]),
                            Document.deleted_at.is_(None),
                        )
                    )
                ).scalar_one_or_none()
                if doc is not None and doc.status == "indexed" and doc.content_hash == content_hash:
                    continue

                doc_id = doc.id if doc is not None else uuid4()
                version = int(dspec["version"])
                stored_path = save_document_bytes(
                    tid, doc_id, version, str(dspec["key"]), raw_bytes
                )
                if doc is None:
                    doc = Document(
                        id=doc_id,
                        tenant_id=tid,
                        owner_id=owner_id,
                        title=str(dspec["key"]),
                        mime_type=str(dspec["mime"]),
                        storage_path=stored_path,
                        content_hash=content_hash,
                        status="queued",
                        active_version=0,
                        latest_version=version,
                    )
                    session.add(doc)
                    await session.flush()
                    for role in dspec["roles"]:
                        session.add(
                            DocumentPermission(
                                tenant_id=tid,
                                document_id=doc.id,
                                subject_type="role",
                                subject_id=str(role),
                                permission="read",
                            )
                        )
                else:
                    doc.storage_path = stored_path
                    doc.content_hash = content_hash
                    doc.latest_version = version
                    doc.status = "queued"

                job = IngestionJob(
                    tenant_id=tid,
                    document_id=doc.id,
                    target_version=version,
                    job_type="ingest",
                    status="queued",
                    stage="queued",
                    idempotency_key=f"seed-{tid.hex[:6]}-{dspec['key']}-{content_hash[:12]}",
                )
                session.add(job)
                await session.flush()
                doc_jobs.append((job.id, tid))

        for job_id, tid in doc_jobs:
            async with app_factory() as session, session.begin():
                await run_ingestion_pipeline(
                    session,
                    job_id=job_id,
                    tenant_id=tid,
                    embedding_service=embedder,
                    qdrant_service=qdrant,
                )

        return tenant_ids
    finally:
        await qdrant.close()
        await admin_engine.dispose()
        await app_engine.dispose()


if __name__ == "__main__":
    ids = asyncio.run(seed_demo_data())
    print(f"Demo seed complete. Tenants: {ids}")
