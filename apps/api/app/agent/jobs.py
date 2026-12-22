"""Agent jobs: the API enqueues, a worker runs, progress is streamed from Redis."""

import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import select, update

from app.agent.runtime import Budget, BudgetExceeded, StepLimitExceeded, run_agent
from app.core.crypto import decrypt_text, encrypt_json, encrypt_text
from app.core.notify import notify_user
from app.core.request_context import reset_request_id, set_request_id
from app.db.models import AgentJob, ChatMessage, Conversation
from app.db.session import get_sessionmaker
from app.llm.gateway import get_gateway
from app.llm.types import Block, Message
from app.rbac.policy import Principal
from app.rbac.principals import load_principal
from app.tools.registry import registry

logger = logging.getLogger(__name__)

EVENTS_TTL_S = 3600
HISTORY_MESSAGES = 12


def events_key(job_id: uuid.UUID) -> str:
    return f"job:{job_id}:events"


async def push_event(redis: Redis, job_id: uuid.UUID, event: dict[str, Any]) -> None:
    key = events_key(job_id)
    await redis.rpush(key, json.dumps(event, ensure_ascii=False))
    await redis.expire(key, EVENTS_TTL_S)


async def create_job(
    user: Principal,
    text: str,
    *,
    channel: str,
    conversation_id: uuid.UUID | None,
    request_id: str | None,
) -> AgentJob:
    async with get_sessionmaker()() as session, session.begin():
        conversation = None
        if conversation_id is not None:
            conversation = await session.get(Conversation, conversation_id)
            if conversation is not None and conversation.user_id != user.id:
                conversation = None  # never continue someone else's conversation (S6)
        if conversation is None:
            conversation = Conversation(user_id=user.id, channel=channel)
            session.add(conversation)
            await session.flush()
        job = AgentJob(
            user_id=user.id,
            conversation_id=conversation.id,
            input_encrypted=encrypt_text(text),
            request_id=request_id,
        )
        session.add(job)
    return job


async def _history(conversation_id: uuid.UUID) -> list[Message]:
    async with get_sessionmaker()() as session:
        rows = (
            await session.scalars(
                select(ChatMessage)
                .where(ChatMessage.conversation_id == conversation_id)
                .order_by(ChatMessage.created_at.desc())
                .limit(HISTORY_MESSAGES)
            )
        ).all()
    return [
        Message(r.role, [Block(type="text", text=decrypt_text(r.content_encrypted))])  # type: ignore[arg-type]
        for r in reversed(rows)
    ]


async def process_job(job_id: uuid.UUID, redis: Redis) -> None:
    """Run one job. Safe to call twice: only the call that moves it out of ``queued`` runs."""
    now = datetime.now(UTC)
    async with get_sessionmaker()() as session, session.begin():
        claimed = await session.scalar(
            update(AgentJob)
            .where(AgentJob.id == job_id, AgentJob.status == "queued")
            .values(status="running", started_at=now)
            .returning(AgentJob.id)
        )
    if claimed is None:
        return
    async with get_sessionmaker()() as session:
        job = await session.get(AgentJob, job_id)
        assert job is not None
        user = await load_principal(session, job.user_id)
    token = set_request_id(job.request_id)
    status, error, result_text = "failed", None, "Xin lỗi, tôi chưa xử lý được yêu cầu này."
    approval_ids: list[str] = []
    try:
        if user is None or not user.is_active:
            error = "inactive_user"
        else:
            text = decrypt_text(job.input_encrypted)
            history = await _history(job.conversation_id)

            async def sink(event: dict[str, Any]) -> None:
                await push_event(redis, job_id, event)

            result = await run_agent(
                user=user,
                text=text,
                gateway=get_gateway(),
                registry=registry,
                history=history,
                budget=Budget(),
                job_id=job_id,
                on_event=sink,
            )
            result_text = result.text or "(trống)"
            approval_ids = result.approvals
            status = "succeeded"
            async with get_sessionmaker()() as session, session.begin():
                session.add(
                    ChatMessage(
                        conversation_id=job.conversation_id,
                        role="user",
                        content_encrypted=encrypt_text(text),
                        trace_id=job.request_id,
                    )
                )
                session.add(
                    ChatMessage(
                        conversation_id=job.conversation_id,
                        role="assistant",
                        content_encrypted=encrypt_text(result_text),
                        trace_id=job.request_id,
                    )
                )
    except (StepLimitExceeded, BudgetExceeded, TimeoutError) as exc:
        error = type(exc).__name__
    except Exception as exc:
        error = type(exc).__name__
        logger.error("agent job failed", exc_info=exc, extra={"event": "agent_job_failed"})
    finally:
        async with get_sessionmaker()() as session, session.begin():
            await session.execute(
                update(AgentJob)
                .where(AgentJob.id == job_id)
                .values(
                    status=status,
                    error=error,
                    result_encrypted=encrypt_json({"text": result_text}),
                    finished_at=datetime.now(UTC),
                )
            )
        await push_event(redis, job_id, {"type": "done", "status": status, "text": result_text})
        await _deliver(job.conversation_id, job.user_id, result_text, approval_ids)
        reset_request_id(token)


async def _deliver(
    conversation_id: uuid.UUID, user_id: uuid.UUID, text: str, approval_ids: list[str]
) -> None:
    """Chat channels get the answer back in the requester's own DM, with Confirm/Cancel
    buttons for every approval the turn created (spec 4.8). Web chat reads the stream."""
    async with get_sessionmaker()() as session:
        channel = await session.scalar(
            select(Conversation.channel).where(Conversation.id == conversation_id)
        )
    if channel != "telegram":
        return
    buttons = [
        pair
        for approval_id in approval_ids
        for pair in (("✅ Xác nhận", f"ap:{approval_id}:y"), ("✖️ Hủy", f"ap:{approval_id}:n"))
    ]
    await notify_user(user_id, text, buttons or None)


QUEUED_GRACE_S = 120
RUNNING_LIMIT_S = 15 * 60


async def recover_stale(now: datetime | None = None) -> dict[str, int]:
    """Beat job. A job still ``queued`` after the grace period lost its broker message
    (worker or Redis was down): send it again; the claim in ``process_job`` keeps it
    single-run. A job ``running`` far past the time budget belonged to a worker that died
    mid-run: it may already have created approvals, so it is failed, not re-run."""
    from datetime import timedelta

    from app.core import audit, queue

    now = now or datetime.now(UTC)
    async with get_sessionmaker()() as session, session.begin():
        queued = list(
            (
                await session.scalars(
                    select(AgentJob.id)
                    .where(
                        AgentJob.status == "queued",
                        AgentJob.created_at < now - timedelta(seconds=QUEUED_GRACE_S),
                    )
                    .limit(100)
                )
            ).all()
        )
        dead = list(
            (
                await session.scalars(
                    update(AgentJob)
                    .where(
                        AgentJob.status == "running",
                        AgentJob.started_at < now - timedelta(seconds=RUNNING_LIMIT_S),
                    )
                    .values(status="failed", error="worker_lost", finished_at=now)
                    .returning(AgentJob.id)
                )
            ).all()
        )
    for job_id in queued:
        queue.send("deptpilot.run_agent_job", [str(job_id)])
    if queued or dead:
        await audit.record(
            "job.recover",
            resource_type="agent_job",
            decision="allow",
            details={"requeued": len(queued), "failed": len(dead)},
        )
    return {"requeued": len(queued), "failed": len(dead)}
