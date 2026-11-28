from typing import ClassVar

from arq.connections import RedisSettings
from arq.cron import cron

from app.core.config import get_settings
from app.workers.eval_worker import process_eval_job
from app.workers.ingestion import (
    process_acl_sync_job,
    process_deletion_job,
    process_ingestion_job,
)
from app.workers.reconciliation import reconcile


class WorkerSettings:
    """Arq worker configuration (lazy-loads ingestion embedding models only)."""

    redis_settings = RedisSettings.from_dsn(get_settings().REDIS_URL)
    functions: ClassVar[list] = [
        process_ingestion_job,
        process_deletion_job,
        process_acl_sync_job,
        process_eval_job,
        reconcile,
    ]
    cron_jobs: ClassVar[list] = [
        cron(reconcile, minute={0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55})
    ]
    max_jobs = 4
    job_timeout = 600
    retry_jobs = True
    max_tries = 3
