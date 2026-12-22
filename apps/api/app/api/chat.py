"""Web chat (spec 4.8): POST /chat enqueues a job, GET /chat/stream streams it (SSE)."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.agent.jobs import create_job, events_key
from app.auth.deps import CurrentUser, RedisDep, require
from app.core.crypto import decrypt_json
from app.core.errors import AppError
from app.core.request_context import get_request_id
from app.db.models import AgentJob
from app.db.session import get_sessionmaker
from app.rbac.policy import Principal

router = APIRouter(tags=["chat"])

STREAM_TIMEOUT_S = 180


def get_enqueue() -> Callable[[uuid.UUID], None]:
    from app.workers.celery_app import enqueue_agent_job

    return enqueue_agent_job


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: uuid.UUID | None = None


class ChatOut(BaseModel):
    job_id: uuid.UUID
    conversation_id: uuid.UUID


@router.post("/chat", status_code=202)
async def post_chat(
    body: ChatIn,
    user: Annotated[Principal, Depends(require("chat:use"))],
    enqueue: Annotated[Callable[[uuid.UUID], None], Depends(get_enqueue)],
) -> ChatOut:
    job = await create_job(
        user,
        body.message,
        channel="web",
        conversation_id=body.conversation_id,
        request_id=get_request_id(),
    )
    enqueue(job.id)
    return ChatOut(job_id=job.id, conversation_id=job.conversation_id)


async def _own_job(job_id: uuid.UUID, user: Principal) -> AgentJob:
    async with get_sessionmaker()() as session:
        job = await session.get(AgentJob, job_id)
    if job is None or job.user_id != user.id:
        raise AppError("not_found", "Job not found", 404)  # 404, not 403: no existence leak
    return job


@router.get("/chat/jobs/{job_id}")
async def get_job(job_id: uuid.UUID, user: CurrentUser) -> dict[str, object]:
    job = await _own_job(job_id, user)
    result = decrypt_json(job.result_encrypted) if job.result_encrypted else None
    return {"job_id": str(job.id), "status": job.status, "error": job.error, "result": result}


@router.get("/chat/stream")
async def stream(
    request: Request,
    user: CurrentUser,
    redis: RedisDep,
    job_id: Annotated[uuid.UUID, Query()],
) -> StreamingResponse:
    await _own_job(job_id, user)

    async def events() -> AsyncIterator[str]:
        index = 0
        loop = asyncio.get_running_loop()
        deadline = loop.time() + STREAM_TIMEOUT_S
        while loop.time() < deadline:
            if await request.is_disconnected():
                return
            items = await redis.lrange(events_key(job_id), index, -1)
            for raw in items:
                item = raw.decode() if isinstance(raw, bytes) else str(raw)
                index += 1
                yield f"data: {item}\n\n"
                if json.loads(item).get("type") == "done":
                    return
            await asyncio.sleep(0.25)
        yield 'data: {"type": "timeout"}\n\n'

    return StreamingResponse(events(), media_type="text/event-stream")
