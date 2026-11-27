import asyncio
from uuid import UUID

from qdrant_client.models import Condition, FieldCondition, Filter, MatchAny, MatchValue
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import set_tenant_context
from app.core.exceptions import AuthzUnavailableError, ForbiddenError
from app.models.document import Document
from app.models.membership import TenantMembership
from app.models.permission import DocumentPermission


class AuthorizationService:
    """Authoritative PostgreSQL-backed authorization resolver (fail-closed)."""

    async def resolve_membership(
        self, db: AsyncSession, user_id: UUID, tenant_id: UUID
    ) -> TenantMembership:
        """Resolve live tenant membership from PostgreSQL.

        Raises 403 if no active membership exists, and 503 on any DB error/timeout.
        """
        settings = get_settings()
        try:
            async def _query() -> TenantMembership | None:
                await set_tenant_context(db, str(tenant_id))
                stmt = select(TenantMembership).where(
                    TenantMembership.tenant_id == tenant_id,
                    TenantMembership.user_id == user_id,
                    TenantMembership.status == "active",
                )
                result = await db.execute(stmt)
                return result.scalar_one_or_none()

            membership = await asyncio.wait_for(
                _query(), timeout=settings.DB_AUTHZ_TIMEOUT_SECONDS
            )
        except (TimeoutError, SQLAlchemyError, OSError) as exc:
            raise AuthzUnavailableError() from exc

        if membership is None:
            raise ForbiddenError("No active membership for this tenant")
        return membership

    def compute_acl_tokens(self, membership: TenantMembership) -> list[str]:
        """Compute live Qdrant ACL filter tokens from an active membership."""
        tokens = [f"role:{role}" for role in membership.roles]
        tokens.append(f"user:{membership.user_id}")
        return tokens

    async def check_document_access(
        self,
        db: AsyncSession,
        user_id: UUID,
        tenant_id: UUID,
        doc_id: UUID,
        permission: str = "read",
    ) -> bool:
        """Verify live document access in PostgreSQL.

        Returns False (never leaks 403 vs 404) when the document does not exist,
        belongs to another tenant, is not indexed/is deleted, or caller lacks ACLs.
        Raises 503 on any DB failure or timeout.
        """
        membership = await self.resolve_membership(db, user_id, tenant_id)
        settings = get_settings()

        try:
            async def _check() -> bool:
                doc_stmt = select(Document).where(
                    Document.id == doc_id,
                    Document.tenant_id == tenant_id,
                    Document.status == "indexed",
                    Document.deleted_at.is_(None),
                )
                doc = (await db.execute(doc_stmt)).scalar_one_or_none()
                if doc is None:
                    return False

                if membership.is_tenant_admin:
                    return True

                allowed_perms = ("read", "manage") if permission == "read" else ("manage",)
                perm_stmt = select(DocumentPermission.id).where(
                    DocumentPermission.tenant_id == tenant_id,
                    DocumentPermission.document_id == doc_id,
                    DocumentPermission.permission.in_(allowed_perms),
                    (
                        (
                            (DocumentPermission.subject_type == "role")
                            & (DocumentPermission.subject_id.in_(membership.roles))
                        )
                        | (
                            (DocumentPermission.subject_type == "user")
                            & (DocumentPermission.subject_id == str(user_id))
                        )
                    ),
                )
                perm = (await db.execute(perm_stmt.limit(1))).scalar_one_or_none()
                return perm is not None

            return await asyncio.wait_for(
                _check(), timeout=settings.DB_AUTHZ_TIMEOUT_SECONDS
            )
        except (TimeoutError, SQLAlchemyError, OSError) as exc:
            raise AuthzUnavailableError() from exc

    async def batch_filter_chunks(
        self,
        db: AsyncSession,
        user_id: UUID,
        tenant_id: UUID,
        chunk_doc_pairs: list[tuple[UUID, UUID, int]],
    ) -> set[UUID]:
        """Batch re-verify retrieved (chunk_id, doc_id, document_version) tuples against PostgreSQL.

        Returns the subset of chunk_ids whose documents remain indexed, non-deleted,
        at their active_version, and currently authorized for the caller.
        """
        if not chunk_doc_pairs:
            return set()

        membership = await self.resolve_membership(db, user_id, tenant_id)
        settings = get_settings()
        doc_ids = list({doc_id for _, doc_id, _ in chunk_doc_pairs})

        try:
            async def _batch() -> set[UUID]:
                if membership.is_tenant_admin:
                    stmt = select(Document.id, Document.active_version).where(
                        Document.tenant_id == tenant_id,
                        Document.id.in_(doc_ids),
                        Document.status == "indexed",
                        Document.deleted_at.is_(None),
                    )
                else:
                    stmt = (
                        select(Document.id, Document.active_version)
                        .join(
                            DocumentPermission,
                            DocumentPermission.document_id == Document.id,
                        )
                        .where(
                            Document.tenant_id == tenant_id,
                            Document.id.in_(doc_ids),
                            Document.status == "indexed",
                            Document.deleted_at.is_(None),
                            DocumentPermission.tenant_id == tenant_id,
                            DocumentPermission.permission.in_(("read", "manage")),
                            (
                                (
                                    (DocumentPermission.subject_type == "role")
                                    & (DocumentPermission.subject_id.in_(membership.roles))
                                )
                                | (
                                    (DocumentPermission.subject_type == "user")
                                    & (DocumentPermission.subject_id == str(user_id))
                                )
                            ),
                        )
                        .distinct()
                    )
                rows = (await db.execute(stmt)).all()
                active_versions = {row[0]: row[1] for row in rows}
                return {
                    chunk_id
                    for chunk_id, doc_id, version in chunk_doc_pairs
                    if active_versions.get(doc_id) == version
                }

            return await asyncio.wait_for(
                _batch(), timeout=settings.DB_AUTHZ_TIMEOUT_SECONDS
            )
        except (TimeoutError, SQLAlchemyError, OSError) as exc:
            raise AuthzUnavailableError() from exc

    async def get_authorized_doc_filter(
        self, db: AsyncSession, user_id: UUID, tenant_id: UUID
    ) -> Filter:
        """Build Qdrant pre-filter payload condition from live PostgreSQL membership."""
        membership = await self.resolve_membership(db, user_id, tenant_id)
        must_conditions: list[Condition] = [
            FieldCondition(key="tenant_id", match=MatchValue(value=str(tenant_id)))
        ]
        if not membership.is_tenant_admin:
            acl_tokens = self.compute_acl_tokens(membership)
            must_conditions.append(
                FieldCondition(key="acl_tokens", match=MatchAny(any=acl_tokens))
            )
        return Filter(must=must_conditions)
