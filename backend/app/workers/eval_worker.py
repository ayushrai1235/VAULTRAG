from uuid import UUID

from sqlalchemy import select

from app.core.database import async_session_factory, set_tenant_context
from app.models.eval_run import EvalRun


async def process_eval_job(
    ctx: dict,
    run_id: str,
    tenant_id: str,
    dataset: str,
    pipeline_mode: str,
    split: str,
) -> None:
    """Arq worker task executing an independent evaluation run into eval_runs/eval_cases."""
    from evals.runner import EvalConfig, EvalRunner

    rid = UUID(run_id)
    tid = UUID(tenant_id)
    runner = EvalRunner(
        EvalConfig(
            dataset_name=dataset,
            pipeline_mode=pipeline_mode,
            split=split,
            tenant_id=tid,
            run_id=rid,
        )
    )
    try:
        await runner.run()
    except (RuntimeError, ValueError, OSError):
        async with async_session_factory() as session, session.begin():
            await set_tenant_context(session, str(tid))
            run = (
                await session.execute(select(EvalRun).where(EvalRun.id == rid))
            ).scalar_one_or_none()
            if run is not None:
                run.status = "failed"
        raise
