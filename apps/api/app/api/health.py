"""Liveness and readiness endpoints (public: they expose no data)."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

import httpx
from fastapi import APIRouter
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from redis.asyncio import Redis
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import get_engine

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])

Check = Callable[[], Awaitable[None]]


async def check_postgres() -> None:
    async with get_engine().connect() as conn:
        await conn.execute(text("SELECT 1"))


async def check_redis() -> None:
    client = Redis.from_url(get_settings().redis_url)
    try:
        await client.ping()
    finally:
        await client.aclose()


async def check_minio() -> None:
    url = get_settings().minio_endpoint.rstrip("/") + "/minio/health/live"
    async with httpx.AsyncClient() as client:
        response = await client.get(url)
        response.raise_for_status()


CHECKS: dict[str, Check] = {
    "postgres": check_postgres,
    "redis": check_redis,
    "minio": check_minio,
}


@router.get("/health")
async def health() -> dict[str, str]:
    """Liveness: the process is up."""
    return {"status": "ok"}


@router.get("/health/ready")
async def ready() -> JSONResponse:
    """Readiness: every dependency answers within the timeout."""
    timeout = get_settings().health_check_timeout_s
    results: dict[str, str] = {}
    for name, check in CHECKS.items():
        try:
            await asyncio.wait_for(check(), timeout=timeout)
            results[name] = "ok"
        except Exception as exc:
            logger.warning("dependency check failed", extra={"event": f"health_{name}_failed"})
            results[name] = "timeout" if isinstance(exc, TimeoutError) else "error"
    healthy = all(v == "ok" for v in results.values())
    return JSONResponse(
        {"status": "ok" if healthy else "degraded", "checks": results},
        status_code=200 if healthy else 503,
    )


@router.get("/metrics", include_in_schema=False)
async def prometheus_metrics() -> Response:
    """Prometheus scrape endpoint. In Compose it is reachable only on the internal network."""
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
