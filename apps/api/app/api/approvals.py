"""Approvals inbox (spec 4.11/4.12)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import select

from app.auth.deps import CurrentUser
from app.core.errors import AppError
from app.db.models import Approval
from app.db.session import get_sessionmaker
from app.tools import approvals as service
from app.tools.registry import registry

router = APIRouter(tags=["approvals"])


class ApprovalOut(BaseModel):
    id: uuid.UUID
    tool_name: str
    summary: str
    hash_prefix: str
    status: str
    requester_id: uuid.UUID
    expires_at: str
    mine: bool


@router.get("/approvals")
async def list_approvals(
    user: CurrentUser,
    status: Annotated[
        str, Query(pattern="^(pending|executed|rejected|expired|failed)$")
    ] = "pending",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ApprovalOut]:
    async with get_sessionmaker()() as session:
        rows = (
            await session.scalars(
                select(Approval)
                .where(Approval.status == status)
                .order_by(Approval.created_at.desc())
                .limit(500)
            )
        ).all()
    visible = [a for a in rows if a.requester_id == user.id or service.may_decide(a, user)]
    return [
        ApprovalOut(
            id=a.id,
            tool_name=a.tool_name,
            summary=a.summary,
            hash_prefix=a.payload_hash[:12],
            status=a.status,
            requester_id=a.requester_id,
            expires_at=a.expires_at.isoformat(),
            mine=a.requester_id == user.id,
        )
        for a in visible[:limit]
    ]


async def _decide(approval_id: uuid.UUID, user: CurrentUser, approve: bool) -> dict[str, object]:
    outcome = await service.decide(approval_id, user, approve=approve, registry=registry)
    codes = {"not_found": 404, "forbidden": 404, "conflict": 409, "expired": 410}
    if outcome.status in codes:
        # Someone who may not decide gets the same answer as for a missing approval.
        message = "Approval not found" if outcome.status == "forbidden" else outcome.message
        raise AppError(
            outcome.status if outcome.status != "forbidden" else "not_found",
            message,
            codes[outcome.status],
        )
    body: dict[str, object] = {"status": outcome.status, "message": outcome.message}
    key = (outcome.result or {}).get("key")
    if isinstance(key, str) and key.startswith("exports/"):
        body["download"] = key.removeprefix("exports/")  # for GET /accounting/exports/{name}
    return body


@router.post("/approvals/{approval_id}/approve")
async def approve(approval_id: uuid.UUID, user: CurrentUser) -> dict[str, object]:
    return await _decide(approval_id, user, True)


@router.post("/approvals/{approval_id}/reject")
async def reject(approval_id: uuid.UUID, user: CurrentUser) -> dict[str, object]:
    return await _decide(approval_id, user, False)
