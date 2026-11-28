from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.authorization import AuthorizationService
from app.core.config import get_settings
from app.core.database import get_db
from app.core.exceptions import ForbiddenError, ResourceNotFoundError
from app.models.job import IngestionJob
from app.schemas.auth import AuthenticatedUser
from app.schemas.job import JobItem, JobListResponse
from app.services.queue import enqueue_ingestion_job

router = APIRouter(prefix="/jobs", tags=["jobs"])
_authz = AuthorizationService()


def _require_tenant_id(user: AuthenticatedUser) -> UUID:
    if user.active_tenant_id is None:
        raise ForbiddenError("No active tenant selected")
    return user.active_tenant_id


@router.get("", response_model=JobListResponse)
async def list_jobs(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> JobListResponse:
    tenant_id = _require_tenant_id(user)
    membership = await _authz.resolve_membership(db, user.user_id, tenant_id)
    if not membership.is_tenant_admin:
        raise ForbiddenError("Only tenant admins may view jobs")

    base_stmt = select(IngestionJob).where(IngestionJob.tenant_id == tenant_id)
    total = int(
        (await db.execute(select(func.count()).select_from(base_stmt.subquery()))).scalar_one()
    )
    rows = (
        await db.execute(
            base_stmt.order_by(IngestionJob.created_at.desc()).limit(limit).offset(offset)
        )
    ).scalars().all()
    return JobListResponse(
        items=[
            JobItem(
                id=j.id,
                tenant_id=j.tenant_id,
                document_id=j.document_id,
                target_version=j.target_version,
                job_type=j.job_type,
                status=j.status,
                stage=j.stage,
                attempts=j.attempts,
                error_code=j.error_code,
                error_detail=j.error_detail,
                created_at=j.created_at,
                updated_at=j.updated_at,
            )
            for j in rows
        ],
        total=total,
    )


@router.get("/{job_id}", response_model=JobItem)
async def get_job(
    job_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> JobItem:
    tenant_id = _require_tenant_id(user)
    membership = await _authz.resolve_membership(db, user.user_id, tenant_id)
    if not membership.is_tenant_admin:
        raise ForbiddenError("Only tenant admins may view jobs")

    job = (
        await db.execute(
            select(IngestionJob).where(
                IngestionJob.id == job_id,
                IngestionJob.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if job is None:
        raise ResourceNotFoundError()

    return JobItem(
        id=job.id,
        tenant_id=job.tenant_id,
        document_id=job.document_id,
        target_version=job.target_version,
        job_type=job.job_type,
        status=job.status,
        stage=job.stage,
        attempts=job.attempts,
        error_code=job.error_code,
        error_detail=job.error_detail,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


@router.post("/{job_id}/retry", response_model=JobItem)
async def retry_job(
    job_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> JobItem:
    tenant_id = _require_tenant_id(user)
    membership = await _authz.resolve_membership(db, user.user_id, tenant_id)
    if not membership.is_tenant_admin:
        raise ForbiddenError("Only tenant admins may retry jobs")

    job = (
        await db.execute(
            select(IngestionJob).where(
                IngestionJob.id == job_id,
                IngestionJob.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if job is None:
        raise ResourceNotFoundError()

    job.status = "queued"
    job.stage = "queued"
    job.attempts = 0
    job.error_code = None
    job.error_detail = None
    await db.flush()
    await db.refresh(job)
    item = JobItem(
        id=job.id,
        tenant_id=job.tenant_id,
        document_id=job.document_id,
        target_version=job.target_version,
        job_type=job.job_type,
        status=job.status,
        stage=job.stage,
        attempts=job.attempts,
        error_code=job.error_code,
        error_detail=job.error_detail,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )
    await db.commit()

    await enqueue_ingestion_job(job.id, tenant_id)
    if get_settings().SYNC_INGESTION:
        await db.refresh(job)
        return JobItem(
            id=job.id,
            tenant_id=job.tenant_id,
            document_id=job.document_id,
            target_version=job.target_version,
            job_type=job.job_type,
            status=job.status,
            stage=job.stage,
            attempts=job.attempts,
            error_code=job.error_code,
            error_detail=job.error_detail,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )
    return item
