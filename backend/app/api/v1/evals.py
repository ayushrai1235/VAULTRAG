from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.authorization import AuthorizationService
from app.core.config import get_settings
from app.core.database import get_db
from app.core.exceptions import ForbiddenError, ResourceNotFoundError
from app.models.eval_case import EvalCase
from app.models.eval_run import EvalRun
from app.schemas.auth import AuthenticatedUser
from app.schemas.eval import (
    EvalCaseItem,
    EvalRunCreateResponse,
    EvalRunItem,
    EvalRunRequest,
)
from app.services.audit import AuditService
from app.services.queue import enqueue_eval_job

router = APIRouter(prefix="/evals", tags=["evals"])
_authz = AuthorizationService()
_audit = AuditService()


def _require_tenant_id(user: AuthenticatedUser) -> UUID:
    if user.active_tenant_id is None:
        raise ForbiddenError("No active tenant selected")
    return user.active_tenant_id


@router.post(
    "/run",
    response_model=EvalRunCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def trigger_eval_run(
    body: EvalRunRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EvalRunCreateResponse:
    tenant_id = _require_tenant_id(user)
    membership = await _authz.resolve_membership(db, user.user_id, tenant_id)
    if not membership.is_tenant_admin:
        raise ForbiddenError("Only tenant admins may run evaluations")

    settings = get_settings()
    run = EvalRun(
        tenant_id=tenant_id,
        config_label=body.pipeline_mode,
        dataset_version=body.dataset,
        dataset_split=body.split,
        commit_sha="working-tree",
        models_json={
            "embedding": settings.DENSE_EMBEDDING_MODEL,
            "sparse": settings.SPARSE_EMBEDDING_MODEL,
            "reranker": settings.RERANKER_MODEL,
            "generator": settings.GENERATION_MODEL,
            "runtime_verifier": settings.VERIFIER_MODEL,
            "offline_judge": settings.EVAL_JUDGE_MODEL,
        },
        metrics_json=None,
        status="running",
    )
    db.add(run)
    await db.flush()

    await _audit.log(
        db,
        tenant_id=tenant_id,
        actor_user_id=user.user_id,
        action="eval_run",
        resource_type="eval_run",
        resource_ids=[str(run.id)],
        outcome="allow",
        metadata={"dataset": body.dataset, "pipeline_mode": body.pipeline_mode},
    )
    await db.commit()

    arq_job_id = await enqueue_eval_job(
        run.id, tenant_id, body.dataset, body.pipeline_mode, body.split
    )
    if settings.SYNC_INGESTION:
        await db.refresh(run)
    job_uuid: UUID | None = None
    if arq_job_id:
        try:
            job_uuid = UUID(arq_job_id)
        except ValueError:
            job_uuid = None
    return EvalRunCreateResponse(run_id=run.id, job_id=job_uuid, status=run.status)


@router.get("", response_model=list[EvalRunItem])
async def list_eval_runs(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[EvalRunItem]:
    tenant_id = _require_tenant_id(user)
    membership = await _authz.resolve_membership(db, user.user_id, tenant_id)
    if not membership.is_tenant_admin:
        raise ForbiddenError("Only tenant admins may view evaluations")

    rows = (
        await db.execute(
            select(EvalRun)
            .where((EvalRun.tenant_id == tenant_id) | (EvalRun.tenant_id.is_(None)))
            .order_by(EvalRun.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()
    return [
        EvalRunItem(
            id=r.id,
            tenant_id=r.tenant_id,
            config_label=r.config_label,
            dataset_version=r.dataset_version,
            dataset_split=r.dataset_split,
            commit_sha=r.commit_sha,
            models_json=r.models_json,
            metrics_json=r.metrics_json,
            status=r.status,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.get("/{run_id}", response_model=EvalRunItem)
async def get_eval_run(
    run_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EvalRunItem:
    tenant_id = _require_tenant_id(user)
    membership = await _authz.resolve_membership(db, user.user_id, tenant_id)
    if not membership.is_tenant_admin:
        raise ForbiddenError("Only tenant admins may view evaluations")

    run = (
        await db.execute(
            select(EvalRun).where(
                EvalRun.id == run_id,
                (EvalRun.tenant_id == tenant_id) | (EvalRun.tenant_id.is_(None)),
            )
        )
    ).scalar_one_or_none()
    if run is None:
        raise ResourceNotFoundError()

    return EvalRunItem(
        id=run.id,
        tenant_id=run.tenant_id,
        config_label=run.config_label,
        dataset_version=run.dataset_version,
        dataset_split=run.dataset_split,
        commit_sha=run.commit_sha,
        models_json=run.models_json,
        metrics_json=run.metrics_json,
        status=run.status,
        created_at=run.created_at,
    )


@router.get("/{run_id}/cases", response_model=list[EvalCaseItem])
async def get_eval_cases(
    run_id: UUID,
    category: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[EvalCaseItem]:
    tenant_id = _require_tenant_id(user)
    membership = await _authz.resolve_membership(db, user.user_id, tenant_id)
    if not membership.is_tenant_admin:
        raise ForbiddenError("Only tenant admins may view evaluation cases")

    run = (
        await db.execute(
            select(EvalRun).where(
                EvalRun.id == run_id,
                (EvalRun.tenant_id == tenant_id) | (EvalRun.tenant_id.is_(None)),
            )
        )
    ).scalar_one_or_none()
    if run is None:
        raise ResourceNotFoundError()

    stmt = select(EvalCase).where(EvalCase.run_id == run_id)
    if category:
        stmt = stmt.where(EvalCase.category == category)
    rows = (await db.execute(stmt.limit(limit).offset(offset))).scalars().all()
    return [
        EvalCaseItem(
            id=c.id,
            run_id=c.run_id,
            case_id=c.case_id,
            category=c.category,
            passed=c.passed,
            retrieved_chunk_ids=list(c.retrieved_chunk_ids),
            cited_anchors_json=c.cited_anchors_json,
            claim_verdicts_json=c.claim_verdicts_json,
            security_violation=c.security_violation,
            latency_ms=c.latency_ms,
            details_json=c.details_json,
        )
        for c in rows
    ]
