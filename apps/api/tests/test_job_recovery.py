"""Stale agent jobs: lost broker messages are re-sent, dead runs are failed (not re-run)."""

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from app.agent.jobs import recover_stale
from app.core import queue
from app.core.crypto import encrypt_text
from app.db.session import get_sessionmaker


async def _job(user_id, status: str, age_s: int) -> str:  # type: ignore[no-untyped-def]
    when = datetime.now(UTC) - timedelta(seconds=age_s)
    async with get_sessionmaker()() as session, session.begin():
        conv = await session.scalar(
            text("INSERT INTO conversations(user_id, channel) VALUES (:u,'web') RETURNING id"),
            {"u": user_id},
        )
        job = await session.scalar(
            text(
                "INSERT INTO agent_jobs(user_id, conversation_id, input_encrypted, status, "
                "created_at, started_at) VALUES (:u,:c,:i,:s,:t,:t) RETURNING id"
            ),
            {"u": user_id, "c": conv, "i": encrypt_text("x"), "s": status, "t": when},
        )
    return str(job)


def test_stale_queued_job_is_resent_and_dead_run_is_failed(make_user) -> None:  # type: ignore[no-untyped-def]
    user = make_user("HR", "employee", "r@example.com")
    sent: list[tuple[str, list[str]]] = []
    queue.set_sender(lambda task, args: sent.append((task, args)))
    try:
        fresh = asyncio.run(_job(user, "queued", 10))
        stale = asyncio.run(_job(user, "queued", 600))
        dead = asyncio.run(_job(user, "running", 3600))
        alive = asyncio.run(_job(user, "running", 60))
        result = asyncio.run(recover_stale())
    finally:
        queue.set_sender(None)
    assert result == {"requeued": 1, "failed": 1}
    assert sent == [("deptpilot.run_agent_job", [stale])]
    assert fresh not in str(sent)

    async def statuses() -> dict[str, str]:
        async with get_sessionmaker()() as session:
            rows = (await session.execute(text("SELECT id::text, status FROM agent_jobs"))).all()
        return dict(rows)  # type: ignore[arg-type]

    s = asyncio.run(statuses())
    assert s[dead] == "failed" and s[alive] == "running" and s[stale] == "queued"
