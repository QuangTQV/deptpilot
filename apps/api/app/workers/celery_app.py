"""Celery app: Redis broker; tasks call async code with asyncio.run."""

import asyncio
import uuid

from celery import Celery

from app.core.config import get_settings
from app.core.logging import configure_logging

settings = get_settings()
celery = Celery("deptpilot", broker=settings.redis_url, backend=None)
celery.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_default_queue="agent",
    worker_hijack_root_logger=False,
    beat_schedule={},
)
configure_logging(settings.log_level)


@celery.task(name="deptpilot.run_agent_job")
def run_agent_job(job_id: str) -> None:
    from redis.asyncio import Redis

    from app.agent.jobs import process_job
    from app.modules import register_all

    register_all()

    async def _run() -> None:
        # A fresh client per task: asyncio.run gives each task its own event loop.
        redis = Redis.from_url(settings.redis_url, decode_responses=True)
        try:
            await process_job(uuid.UUID(job_id), redis)
        finally:
            await redis.aclose()

    asyncio.run(_run())


def enqueue_agent_job(job_id: uuid.UUID) -> None:
    run_agent_job.delay(str(job_id))
