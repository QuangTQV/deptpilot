"""Gauges read from the database at scrape time, so they are right whichever process
(API or worker) changed the rows. Raw SQL keeps this layer free of module imports."""

import logging

from sqlalchemy import text

from app.db.session import get_sessionmaker
from app.observability import metrics

logger = logging.getLogger(__name__)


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
    metrics.invoices_by_status.clear()
    for status, count in invoices:
        metrics.invoices_by_status.labels(status).set(count)
    metrics.drafts_by_status.clear()
    for status, count in drafts:
        metrics.drafts_by_status.labels(status).set(count)
