import hashlib
import json
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, Header, Query, UploadFile, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.authorization import AuthorizationService
from app.core.config import get_settings
from app.core.constants import ErrorCode
from app.core.database import get_db, set_tenant_context
from app.core.exceptions import ForbiddenError, ResourceNotFoundError, VaultRAGError
from app.core.rate_limit import enforce_rate_limit
from app.models.chunk import DocumentChunk
from app.models.document import Document
from app.models.job import IngestionJob
from app.models.permission import DocumentPermission
from app.schemas.auth import AuthenticatedUser
from app.schemas.document import (
    DocumentListItem,
    DocumentListResponse,
    DocumentPageResponse,
    PageChunkItem,
    PermissionGrant,
    PermissionUpdateRequest,
    UploadResponse,
)
from app.services.audit import AuditService
from app.services.queue import (
    enqueue_acl_sync_job,
    enqueue_deletion_job,
    enqueue_ingestion_job,
)
from app.services.storage import save_document_bytes

router = APIRouter(prefix="/documents", tags=["documents"])
_authz = AuthorizationService()
_audit = AuditService()


def _detect_and_validate_mime(filename: str, content_type: str | None, data: bytes) -> str:
    """Validate MIME using file magic bytes rather than trusting extension alone."""
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if b"\x00" not in data[:4096]:
        ext = (filename or "").lower()
        if ext.endswith((".md", ".markdown")) or content_type == "text/markdown":
            try:
                data[:8192].decode("utf-8")
                return "text/markdown"
            except UnicodeDecodeError:
                pass
    raise VaultRAGError(
        detail="Unsupported file type. Only PDF and UTF-8 Markdown files are accepted.",
        status_code=status.HTTP_400_BAD_REQUEST,
        code=ErrorCode.ERR_UNSUPPORTED_MIME.value,
    )


def _require_tenant_id(user: AuthenticatedUser) -> UUID:
    if user.active_tenant_id is None:
        raise ForbiddenError("No active tenant selected")
    return user.active_tenant_id


@router.post(
    "/upload",
    response_model=UploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_document(
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    permissions_json: str | None = Form(default=None),
    overwrite: bool = Form(default=False),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UploadResponse:
    if not idempotency_key:
        raise VaultRAGError(
            detail="Missing required Idempotency-Key header",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    tenant_id = _require_tenant_id(user)
    membership = await _authz.resolve_membership(db, user.user_id, tenant_id)
    if not membership.is_tenant_admin:
        raise ForbiddenError("Only tenant admins may upload documents")

    await enforce_rate_limit(
        scope="documents_upload",
        identifier=f"{tenant_id}:{user.user_id}",
        max_requests=10,
        window_seconds=60,
        detail="Upload rate limit exceeded. Please wait before uploading more files.",
    )

    # Idempotency check
    existing_job = (
        await db.execute(
            select(IngestionJob).where(
                IngestionJob.tenant_id == tenant_id,
                IngestionJob.idempotency_key == idempotency_key,
            )
        )
    ).scalar_one_or_none()
    if existing_job is not None:
        return UploadResponse(
            doc_id=existing_job.document_id,
            job_id=existing_job.id,
            status=existing_job.status,
        )

    settings = get_settings()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    chunk_size = 1024 * 1024  # 1 MB bounded chunks
    chunks_buf: list[bytes] = []
    total_bytes = 0
    while True:
        part = await file.read(chunk_size)
        if not part:
            break
        total_bytes += len(part)
        if total_bytes > max_bytes:
            raise VaultRAGError(
                detail=f"File exceeds maximum size of {settings.MAX_UPLOAD_SIZE_MB} MB.",
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                code=ErrorCode.ERR_FILE_TOO_LARGE.value,
            )
        chunks_buf.append(part)
    raw_bytes = b"".join(chunks_buf)

    mime_type = _detect_and_validate_mime(
        file.filename or "document", file.content_type, raw_bytes
    )
    content_hash = hashlib.sha256(raw_bytes).hexdigest()

    # Parse optional permissions JSON
    grants: list[PermissionGrant] = [
        PermissionGrant(subject_type="role", subject_id="public", permission="read")
    ]
    if permissions_json:
        try:
            raw_list = json.loads(permissions_json)
            grants = [PermissionGrant.model_validate(item) for item in raw_list]
        except Exception as exc:
            raise VaultRAGError(
                detail=f"Invalid permissions_json payload: {exc}",
                status_code=status.HTTP_400_BAD_REQUEST,
            ) from exc

    # Duplicate content_hash detection per tenant
    dup_doc = (
        await db.execute(
            select(Document).where(
                Document.tenant_id == tenant_id,
                Document.content_hash == content_hash,
                Document.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()

    if dup_doc is not None and not overwrite:
        raise VaultRAGError(
            detail="A document with identical content already exists. Pass overwrite=true to create a new version.",
            status_code=status.HTTP_409_CONFLICT,
        )

    if dup_doc is not None and overwrite:
        doc = dup_doc
        doc.latest_version += 1
        target_version = doc.latest_version
        doc.status = "queued"
        doc.storage_path = save_document_bytes(
            tenant_id, doc.id, target_version, file.filename or doc.title, raw_bytes
        )
    else:
        doc_id = uuid4()
        target_version = 1
        doc_title = (title or file.filename or "Untitled").strip()[:255]
        storage_path = save_document_bytes(
            tenant_id, doc_id, target_version, file.filename or doc_title, raw_bytes
        )
        doc = Document(
            id=doc_id,
            tenant_id=tenant_id,
            owner_id=user.user_id,
            title=doc_title,
            mime_type=mime_type,
            storage_path=storage_path,
            content_hash=content_hash,
            status="queued",
            active_version=0,
            latest_version=1,
        )
        db.add(doc)
        await db.flush()

        for g in grants:
            db.add(
                DocumentPermission(
                    tenant_id=tenant_id,
                    document_id=doc.id,
                    subject_type=g.subject_type,
                    subject_id=g.subject_id,
                    permission=g.permission,
                )
            )

    job = IngestionJob(
        tenant_id=tenant_id,
        document_id=doc.id,
        target_version=target_version,
        job_type="reindex" if (dup_doc is not None and overwrite) else "ingest",
        status="queued",
        stage="queued",
        idempotency_key=idempotency_key,
    )
    db.add(job)
    await db.flush()

    await _audit.log(
        db,
        tenant_id=tenant_id,
        actor_user_id=user.user_id,
        action="upload",
        resource_type="document",
        resource_ids=[str(doc.id)],
        outcome="allow",
        metadata={"mime_type": mime_type, "target_version": target_version},
    )
    await db.commit()

    await enqueue_ingestion_job(job.id, tenant_id)
    if settings.SYNC_INGESTION:
        await db.refresh(job)
    return UploadResponse(doc_id=doc.id, job_id=job.id, status=job.status)


@router.get("", response_model=DocumentListResponse)
async def list_documents(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DocumentListResponse:
    tenant_id = _require_tenant_id(user)
    membership = await _authz.resolve_membership(db, user.user_id, tenant_id)

    base_stmt = select(Document).where(
        Document.tenant_id == tenant_id,
        Document.deleted_at.is_(None),
    )
    if status_filter:
        base_stmt = base_stmt.where(Document.status == status_filter)

    if not membership.is_tenant_admin:
        permitted_doc_ids = select(DocumentPermission.document_id).where(
            DocumentPermission.tenant_id == tenant_id,
            DocumentPermission.permission.in_(("read", "manage")),
            (
                (
                    (DocumentPermission.subject_type == "role")
                    & (DocumentPermission.subject_id.in_(membership.roles))
                )
                | (
                    (DocumentPermission.subject_type == "user")
                    & (DocumentPermission.subject_id == str(user.user_id))
                )
            ),
        )
        base_stmt = base_stmt.where(
            Document.status == "indexed",
            Document.id.in_(permitted_doc_ids),
        )

    total = int(
        (await db.execute(select(func.count()).select_from(base_stmt.subquery()))).scalar_one()
    )
    docs = (
        await db.execute(
            base_stmt.order_by(Document.created_at.desc()).limit(limit).offset(offset)
        )
    ).scalars().all()

    doc_ids = [d.id for d in docs]
    scopes_map: dict[UUID, list[str]] = {d.id: [] for d in docs}
    if doc_ids:
        perms = (
            await db.execute(
                select(DocumentPermission).where(
                    DocumentPermission.tenant_id == tenant_id,
                    DocumentPermission.document_id.in_(doc_ids),
                )
            )
        ).scalars().all()
        for p in perms:
            scopes_map[p.document_id].append(f"{p.subject_type}:{p.subject_id}")

    items = [
        DocumentListItem(
            id=d.id,
            title=d.title,
            status=d.status,
            active_version=d.active_version,
            latest_version=d.latest_version,
            total_pages=d.total_pages,
            chunk_count=d.chunk_count,
            access_scope=sorted(set(scopes_map.get(d.id, []))),
            mime_type=d.mime_type,
            language=d.language,
            error_code=d.error_code,
            error_message=d.error_message,
            created_at=d.created_at,
            updated_at=d.updated_at,
        )
        for d in docs
    ]
    return DocumentListResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/{doc_id}/page/{page}", response_model=DocumentPageResponse)
async def get_document_page(
    doc_id: UUID,
    page: int,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DocumentPageResponse:
    """Live PostgreSQL ACL check on every page/citation inspection request."""
    tenant_id = _require_tenant_id(user)
    allowed = await _authz.check_document_access(db, user.user_id, tenant_id, doc_id)
    if not allowed:
        await _audit.log(
            db,
            tenant_id=tenant_id,
            actor_user_id=user.user_id,
            action="authz_denied",
            resource_type="document_page",
            resource_ids=[str(doc_id)],
            outcome="deny",
            metadata={"page": page},
        )
        await db.commit()
        raise ResourceNotFoundError()

    doc = (
        await db.execute(
            select(Document).where(Document.id == doc_id, Document.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if doc is None:
        raise ResourceNotFoundError()

    chunks = (
        await db.execute(
            select(DocumentChunk)
            .where(
                DocumentChunk.tenant_id == tenant_id,
                DocumentChunk.document_id == doc_id,
                DocumentChunk.document_version == doc.active_version,
                (
                    (DocumentChunk.page_number == page)
                    | ((DocumentChunk.anchor_type == "section") & (page == 1))
                ),
            )
            .order_by(DocumentChunk.chunk_index.asc())
        )
    ).scalars().all()
    if not chunks:
        raise ResourceNotFoundError()

    await _audit.log(
        db,
        tenant_id=tenant_id,
        actor_user_id=user.user_id,
        action="view_page",
        resource_type="document_page",
        resource_ids=[str(doc_id)],
        outcome="allow",
        metadata={"page": page, "version": doc.active_version},
    )
    await db.commit()

    return DocumentPageResponse(
        doc_id=doc.id,
        doc_title=doc.title,
        document_version=doc.active_version,
        page_number=page,
        total_pages=doc.total_pages,
        chunks=[
            PageChunkItem(
                chunk_id=c.id,
                chunk_index=c.chunk_index,
                anchor_type="section" if c.anchor_type == "section" else "page",
                page_number=c.page_number,
                section_heading=c.section_heading,
                raw_text=c.raw_text,
                document_version=c.document_version,
            )
            for c in chunks
        ],
    )


@router.patch("/{doc_id}/permissions", status_code=status.HTTP_200_OK)
async def update_permissions(
    doc_id: UUID,
    body: PermissionUpdateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    tenant_id = _require_tenant_id(user)
    membership = await _authz.resolve_membership(db, user.user_id, tenant_id)
    if not membership.is_tenant_admin:
        raise ForbiddenError("Only tenant admins may update document permissions")

    await set_tenant_context(db, str(tenant_id))
    doc = (
        await db.execute(
            select(Document).where(
                Document.id == doc_id,
                Document.tenant_id == tenant_id,
                Document.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if doc is None:
        raise ResourceNotFoundError()

    await db.execute(
        delete(DocumentPermission).where(
            DocumentPermission.tenant_id == tenant_id,
            DocumentPermission.document_id == doc_id,
        )
    )
    for grant in body.permissions:
        db.add(
            DocumentPermission(
                tenant_id=tenant_id,
                document_id=doc_id,
                subject_type=grant.subject_type,
                subject_id=grant.subject_id,
                permission=grant.permission,
            )
        )

    await _audit.log(
        db,
        tenant_id=tenant_id,
        actor_user_id=user.user_id,
        action="acl_update",
        resource_type="document",
        resource_ids=[str(doc_id)],
        outcome="allow",
        metadata={"grant_count": len(body.permissions)},
    )
    await db.commit()

    await enqueue_acl_sync_job(doc_id, tenant_id)
    return {"status": "updated"}


@router.post(
    "/{doc_id}/reindex",
    response_model=UploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def reindex_document(
    doc_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UploadResponse:
    tenant_id = _require_tenant_id(user)
    membership = await _authz.resolve_membership(db, user.user_id, tenant_id)
    if not membership.is_tenant_admin:
        raise ForbiddenError("Only tenant admins may reindex documents")

    await set_tenant_context(db, str(tenant_id))
    doc = (
        await db.execute(
            select(Document).where(
                Document.id == doc_id,
                Document.tenant_id == tenant_id,
                Document.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if doc is None:
        raise ResourceNotFoundError()

    doc.latest_version += 1
    doc.status = "queued"
    job = IngestionJob(
        tenant_id=tenant_id,
        document_id=doc.id,
        target_version=doc.latest_version,
        job_type="reindex",
        status="queued",
        stage="queued",
        idempotency_key=f"reindex-{doc.id}-v{doc.latest_version}-{uuid4().hex[:8]}",
    )
    db.add(job)
    await db.flush()
    await db.commit()

    await enqueue_ingestion_job(job.id, tenant_id)
    if settings.SYNC_INGESTION:
        await db.refresh(job)
    return UploadResponse(doc_id=doc.id, job_id=job.id, status=job.status)


@router.delete("/{doc_id}", status_code=status.HTTP_202_ACCEPTED)
async def delete_document(
    doc_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    tenant_id = _require_tenant_id(user)
    membership = await _authz.resolve_membership(db, user.user_id, tenant_id)
    if not membership.is_tenant_admin:
        raise ForbiddenError("Only tenant admins may delete documents")

    await set_tenant_context(db, str(tenant_id))
    doc = (
        await db.execute(
            select(Document).where(
                Document.id == doc_id,
                Document.tenant_id == tenant_id,
                Document.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if doc is None:
        raise ResourceNotFoundError()

    # Synchronously hide from retrieval & citation views before async cleanup
    doc.status = "deleting"
    doc.deleted_at = datetime.now(UTC)
    await _audit.log(
        db,
        tenant_id=tenant_id,
        actor_user_id=user.user_id,
        action="delete",
        resource_type="document",
        resource_ids=[str(doc_id)],
        outcome="allow",
    )
    await db.commit()

    await enqueue_deletion_job(doc_id, tenant_id)
    return {"status": "deleted" if get_settings().SYNC_INGESTION else "deleting"}
