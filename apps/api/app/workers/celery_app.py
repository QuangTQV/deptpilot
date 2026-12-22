"""Celery app: Redis broker; tasks call async code with asyncio.run."""

import asyncio
import os
import uuid
from collections.abc import Awaitable, Callable

from celery import Celery
from celery.signals import worker_init, worker_process_init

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
    beat_schedule={
        "publish-due-posts": {"task": "deptpilot.publish_due_posts", "schedule": 60.0},
        "recover-stale-jobs": {"task": "deptpilot.recover_stale_jobs", "schedule": 120.0},
    },
)
configure_logging(settings.log_level)


@worker_init.connect
def _metrics_server(**_: object) -> None:
    """Worker metrics (LLM calls, agent steps, tools, invoices) live in the prefork children,
    so they are written to PROMETHEUS_MULTIPROC_DIR and served from the main process."""
    path = os.environ.get("PROMETHEUS_MULTIPROC_DIR")
    port = os.environ.get("WORKER_METRICS_PORT")
    if not path or not port:
        return
    from prometheus_client import CollectorRegistry, start_http_server
    from prometheus_client.multiprocess import MultiProcessCollector

    os.makedirs(path, exist_ok=True)
    for name in os.listdir(path):  # stale files from a previous run would double-count
        os.unlink(os.path.join(path, name))
    registry = CollectorRegistry()
    MultiProcessCollector(registry, path)  # type: ignore[no-untyped-call]
    start_http_server(int(port), registry=registry)


@worker_process_init.connect
def _child_logging(**_: object) -> None:
    # Prefork children need the JSON handler too, or task errors never reach the logs.
    configure_logging(settings.log_level)


def run_async(coro_factory: Callable[[], Awaitable[None]]) -> None:
    """Run one task's coroutine in a fresh event loop. The DB pool is bound to the loop
    that opened its connections, so it is disposed before the loop closes; otherwise the
    next task in this process fails before it can even claim its job."""
    from app.db.session import get_engine

    async def _wrapped() -> None:
        try:
            await coro_factory()
        finally:
            await get_engine().dispose()

    asyncio.run(_wrapped())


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

    run_async(_run)


def enqueue_agent_job(job_id: uuid.UUID) -> None:
    run_agent_job.delay(str(job_id))


@celery.task(name="deptpilot.process_invoice")
def process_invoice(invoice_id: str) -> None:
    from app.llm.gateway import get_gateway
    from app.modules.accounting import service

    async def _run() -> None:
        await service.process(uuid.UUID(invoice_id), get_gateway())

    run_async(_run)


@celery.task(name="deptpilot.publish_due_posts")
def publish_due_posts() -> None:
    from app.modules.marketing import service

    async def _run() -> None:
        await service.publish_due()

    run_async(_run)


@celery.task(name="deptpilot.recover_stale_jobs")
def recover_stale_jobs() -> None:
    from app.agent.jobs import recover_stale

    async def _run() -> None:
        await recover_stale()

    run_async(_run)
