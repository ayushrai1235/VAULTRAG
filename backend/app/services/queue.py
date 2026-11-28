from uuid import UUID

from arq import ArqRedis, create_pool
from arq.connections import RedisSettings

from app.core.config import get_settings

_redis_pool: ArqRedis | None = None


async def get_arq_pool() -> ArqRedis:
    """Lazily initialize and return the Arq Redis connection pool."""
    global _redis_pool
    if _redis_pool is None:
        settings = get_settings()
        if not settings.REDIS_URL.strip():
            raise RuntimeError("REDIS_URL is not configured")
        _redis_pool = await create_pool(RedisSettings.from_dsn(settings.REDIS_URL))
    return _redis_pool


async def close_arq_pool() -> None:
    """Close the shared Arq Redis pool on shutdown."""
    global _redis_pool
    if _redis_pool is not None:
        await _redis_pool.close()
        _redis_pool = None


async def enqueue_ingestion_job(job_id: UUID, tenant_id: UUID) -> None:
    if get_settings().SYNC_INGESTION:
        from app.workers.ingestion import process_ingestion_job

        await process_ingestion_job({}, str(job_id), str(tenant_id))
        return
    pool = await get_arq_pool()
    await pool.enqueue_job("process_ingestion_job", str(job_id), str(tenant_id))


async def enqueue_deletion_job(doc_id: UUID, tenant_id: UUID) -> None:
    if get_settings().SYNC_INGESTION:
        from app.workers.ingestion import process_deletion_job

        await process_deletion_job({}, str(doc_id), str(tenant_id))
        return
    pool = await get_arq_pool()
    await pool.enqueue_job("process_deletion_job", str(doc_id), str(tenant_id))


async def enqueue_acl_sync_job(doc_id: UUID, tenant_id: UUID) -> None:
    if get_settings().SYNC_INGESTION:
        from app.workers.ingestion import process_acl_sync_job

        await process_acl_sync_job({}, str(doc_id), str(tenant_id))
        return
    pool = await get_arq_pool()
    await pool.enqueue_job("process_acl_sync_job", str(doc_id), str(tenant_id))


async def enqueue_eval_job(
    run_id: UUID,
    tenant_id: UUID,
    dataset: str,
    pipeline_mode: str,
    split: str,
) -> str | None:
    if get_settings().SYNC_INGESTION:
        from app.workers.eval_worker import process_eval_job

        await process_eval_job({}, str(run_id), str(tenant_id), dataset, pipeline_mode, split)
        return None
    pool = await get_arq_pool()
    job = await pool.enqueue_job(
        "process_eval_job",
        str(run_id),
        str(tenant_id),
        dataset,
        pipeline_mode,
        split,
    )
    return job.job_id if job is not None else None
