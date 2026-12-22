"""Marketing HTTP API. Submit/approve/schedule go through the tools, so they produce
approval cards confirmed at ``/approvals/{id}/approve`` (hash-bound to the body)."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.auth.deps import CurrentUser, enforce, require
from app.core import audit, pagination
from app.core.errors import AppError
from app.db.session import get_sessionmaker
from app.modules.marketing import analytics, service
from app.modules.marketing.models import CampaignMetric, ContentDraft, SandboxPost
from app.rbac.policy import Principal, Resource
from app.tools.base import ToolContext
from app.tools.registry import registry
from app.tools.runner import ToolRunner

router = APIRouter(prefix="/marketing", tags=["marketing"])
MAX_CSV = 2 * 1024 * 1024


async def _scope(kind: str, record_id: uuid.UUID | None = None) -> Resource:
    return Resource(
        kind,
        department_id=await service.marketing_department_id(),
        id=str(record_id) if record_id else None,
    )


def _out(d: ContentDraft) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "channel": d.channel,
        "title": d.title,
        "body": d.body,
        "status": d.status,
        "violations": d.validation.get("violations", []),
        "body_hash": service.body_hash(d.body),
        "scheduled_at": d.scheduled_at.isoformat() if d.scheduled_at else None,
        "published_at": d.published_at.isoformat() if d.published_at else None,
    }


def _error(exc: service.DraftError) -> AppError:
    return AppError(exc.code, str(exc), 404 if exc.code == "not_found" else 409)


async def _tool(user: Principal, name: str, args: dict[str, Any]) -> dict[str, Any]:
    result = await ToolRunner(registry).execute(ToolContext(user), name, args)
    if result.status == "denied":
        raise AppError("forbidden", "Not allowed", 403)
    if result.status == "error":
        raise AppError("invalid", str(result.data.get("error", "invalid")), 409)
    return {
        "status": result.status,
        "approval_id": str(result.approval_id),
        "summary": result.data.get("summary"),
    }


@router.get("/drafts")
async def list_drafts(
    user: Annotated[Principal, Depends(require("draft:read"))],
    status: Annotated[str | None, Query(max_length=20)] = None,
    before: Annotated[str | None, Query(max_length=80, description="Keyset cursor")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    await enforce(user, "draft:read", await _scope("drafts"))
    query = pagination.apply(
        select(ContentDraft), ContentDraft.created_at, ContentDraft.id, before, limit
    )
    if status:
        query = query.where(ContentDraft.status == status)
    async with get_sessionmaker()() as session:
        rows = (await session.scalars(query)).all()
    return {
        "items": [_out(d) for d in rows],
        "next_cursor": pagination.encode(rows[-1].created_at, rows[-1].id)
        if len(rows) == limit
        else None,
    }


class DraftIn(BaseModel):
    channel: Literal["facebook", "linkedin", "email"]
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=10_000)


@router.post("/drafts", status_code=201)
async def create_draft(body: DraftIn, user: CurrentUser) -> dict[str, Any]:
    await enforce(user, "draft:create", await _scope("drafts"))
    try:
        draft = await service.create(user.id, body.channel, body.title, body.body)
    except service.DraftError as exc:
        raise _error(exc) from exc
    return _out(draft)


async def _load(draft_id: uuid.UUID, user: Principal) -> ContentDraft:
    await enforce(user, "draft:read", await _scope("draft", draft_id))
    try:
        return await service.get(draft_id)
    except service.DraftError as exc:
        raise _error(exc) from exc


@router.get("/drafts/{draft_id}")
async def get_draft(draft_id: uuid.UUID, user: CurrentUser) -> dict[str, Any]:
    return _out(await _load(draft_id, user))


class EditIn(BaseModel):
    body: str = Field(min_length=1, max_length=10_000)
    title: str | None = Field(default=None, max_length=200)


@router.patch("/drafts/{draft_id}")
async def edit_draft(draft_id: uuid.UUID, body: EditIn, user: CurrentUser) -> dict[str, Any]:
    await _load(draft_id, user)
    await enforce(user, "draft:create", await _scope("draft", draft_id))
    try:
        draft = await service.edit(draft_id, user.id, body.body, body.title)
    except service.DraftError as exc:
        raise _error(exc) from exc
    return _out(draft)


class HashIn(BaseModel):
    body_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    note: str = Field(default="", max_length=200)


@router.post("/drafts/{draft_id}/submit")
async def submit(draft_id: uuid.UUID, body: HashIn, user: CurrentUser) -> dict[str, Any]:
    return await _tool(
        user, "submit_draft", {"draft_id": str(draft_id), "body_hash": body.body_hash}
    )


@router.post("/drafts/{draft_id}/approve")
async def approve(draft_id: uuid.UUID, body: HashIn, user: CurrentUser) -> dict[str, Any]:
    return await _tool(user, "approve_draft", {"draft_id": str(draft_id), **body.model_dump()})


@router.post("/drafts/{draft_id}/request-changes")
async def request_changes(draft_id: uuid.UUID, body: HashIn, user: CurrentUser) -> dict[str, str]:
    await enforce(user, "draft:approve", await _scope("draft", draft_id))
    try:
        draft = await service.decide(
            draft_id, user.id, body.body_hash, approve=False, note=body.note
        )
    except service.DraftError as exc:
        raise _error(exc) from exc
    return {"status": draft.status}


class ScheduleIn(BaseModel):
    publish_at: datetime


@router.post("/drafts/{draft_id}/schedule")
async def schedule(draft_id: uuid.UUID, body: ScheduleIn, user: CurrentUser) -> dict[str, Any]:
    return await _tool(
        user,
        "schedule_post",
        {"draft_id": str(draft_id), "publish_at": body.publish_at.isoformat()},
    )


@router.get("/feed")
async def feed(user: Annotated[Principal, Depends(require("draft:read"))]) -> list[Any]:
    await enforce(user, "draft:read", await _scope("sandbox_feed"))
    async with get_sessionmaker()() as session:
        rows = (
            await session.scalars(
                select(SandboxPost).order_by(SandboxPost.published_at.desc()).limit(100)
            )
        ).all()
    return [
        {
            "id": str(p.id),
            "channel": p.channel,
            "body": p.body,
            "published_at": p.published_at.isoformat(),
            "draft_id": str(p.draft_id),
        }
        for p in rows
    ]


@router.post("/campaigns", status_code=201)
async def upload_campaign_csv(
    user: Annotated[Principal, Depends(require("metrics:upload"))],
    file: Annotated[UploadFile, File()],
) -> dict[str, Any]:
    await enforce(user, "metrics:upload", await _scope("campaign_metrics"))
    data = await file.read(MAX_CSV + 1)
    if len(data) > MAX_CSV:
        raise AppError("too_large", "CSV larger than 2 MB", 413)
    try:
        rows = analytics.parse_csv(data)
    except analytics.CsvError as exc:
        await audit.record(
            "campaign.upload",
            actor_id=user.id,
            resource_type="campaign_csv",
            decision="rejected",
            details={"reason": exc.code, "row": exc.row},
        )
        raise AppError(f"csv_{exc.code}", str(exc), 422) from exc
    upload_id = uuid.uuid4()
    async with get_sessionmaker()() as session, session.begin():
        for r in rows:
            session.add(
                CampaignMetric(
                    upload_id=upload_id,
                    uploaded_by=user.id,
                    campaign=r.campaign,
                    channel=r.channel,
                    date=r.date,
                    impressions=r.impressions,
                    clicks=r.clicks,
                    cost=r.cost,
                    conversions=r.conversions,
                    revenue=r.revenue,
                )
            )
    await audit.record(
        "campaign.upload",
        actor_id=user.id,
        resource_type="campaign_csv",
        resource_id=str(upload_id),
        decision="allow",
        details={"rows": len(rows)},
    )
    return {"upload_id": str(upload_id), "rows": len(rows)}


@router.post("/campaigns/{upload_id}/analyze")
async def analyze(upload_id: uuid.UUID, user: CurrentUser) -> dict[str, Any]:
    result = await ToolRunner(registry).execute(
        ToolContext(user), "analyze_campaign_csv", {"upload_id": str(upload_id)}
    )
    if result.status == "denied":
        raise AppError("forbidden", "Not allowed", 403)
    if result.status == "error":
        raise AppError("invalid", str(result.data.get("error", "invalid")), 409)
    return result.data
