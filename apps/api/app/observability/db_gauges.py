"""Gauges read from the database at scrape time, so they are right whichever process
(API or worker) changed the rows. Raw SQL keeps this layer free of module imports."""

import logging

from prometheus_client import Gauge
from sqlalchemy import text

from app.db.session import get_sessionmaker
from app.observability import metrics

logger = logging.getLogger(__name__)

# Status labels this process has reported. A status whose rows are all gone must drop to 0:
# Gauge.clear() does not reset values already written in multiprocess mode, so a vanished
# status used to keep its last count on the dashboard.
_seen: dict[str, set[str]] = {"invoices": set(), "drafts": set()}


def _set_statuses(gauge: Gauge, kind: str, rows: list[tuple[str, int]]) -> None:
    current = {str(status): int(count) for status, count in rows}
    for status in _seen[kind] | current.keys():
        gauge.labels(status).set(current.get(status, 0))
    _seen[kind] |= current.keys()


async def refresh() -> None:
    try:
        async with get_sessionmaker()() as session:
            queued = await session.scalar(
                text("SELECT count(*) FROM agent_jobs WHERE status = 'queued'")
            )
            pending, oldest = (
                await session.execute(
                    text(
                        "SELECT count(*), coalesce(extract(epoch FROM now() - min(created_at)), 0) "
                        "FROM approvals WHERE status = 'pending' AND expires_at > now()"
                    )
                )
            ).one()
            invoices = (
                await session.execute(text("SELECT status, count(*) FROM invoices GROUP BY status"))
            ).all()
            drafts = (
                await session.execute(
                    text("SELECT status, count(*) FROM content_drafts GROUP BY status")
                )
            ).all()
    except Exception:
        logger.warning("metrics db refresh failed", extra={"event": "metrics_db_failed"})
        return
    metrics.queue_depth.set(queued or 0)
    metrics.approvals_pending.set(pending or 0)
    metrics.approvals_oldest_pending_seconds.set(float(oldest or 0))
    _set_statuses(metrics.invoices_by_status, "invoices", [tuple(r) for r in invoices])
    _set_statuses(metrics.drafts_by_status, "drafts", [tuple(r) for r in drafts])
