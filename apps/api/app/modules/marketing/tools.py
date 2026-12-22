"""Marketing tools (spec 7.2). Drafts belong to the MARKETING department."""

import uuid
from datetime import datetime
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db.session import get_sessionmaker
from app.llm.gateway import get_gateway
from app.modules.marketing import analytics, brand, service
from app.modules.marketing.models import CampaignMetric
from app.rag.service import retrieve
from app.rbac.policy import Resource
from app.tools.base import Tool, ToolContext, ToolInputError
from app.tools.registry import registry

Channel = Literal["facebook", "linkedin", "email"]
HASH = Field(pattern=r"^[0-9a-f]{64}$", description="body_hash shown with the draft")


async def _scope(
    kind: str, owner_id: uuid.UUID | None = None, record_id: uuid.UUID | None = None
) -> Resource:
    return Resource(
        kind,
        department_id=await service.marketing_department_id(),
        owner_id=owner_id,
        id=str(record_id) if record_id else None,
    )


async def _draft(draft_id: uuid.UUID) -> Any:
    try:
        return await service.get(draft_id)
    except service.DraftError as exc:
        raise ToolInputError(str(exc)) from exc


class DraftIn(BaseModel):
    channel: Channel
    brief: str = Field(min_length=5, max_length=1000)
    title: str = Field(default="", max_length=200)


class DraftPost(Tool):
    name: ClassVar[str] = "draft_post"
    description: ClassVar[str] = (
        "Soạn một bài nháp theo yêu cầu, dựa trên tài liệu thương hiệu; chỉ lưu bản nháp."
    )
    InputModel: ClassVar[type[BaseModel]] = DraftIn
    risk = "write"
    permission: ClassVar[str] = "draft:create"
    # Saving a private draft has no effect outside the workspace (ADR-0010).
    requires_confirmation_override = False

    async def resource(self, ctx: ToolContext, args: BaseModel) -> Resource | None:
        return await _scope("drafts")

    async def run(self, ctx: ToolContext, args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, DraftIn)
        hits = await retrieve(args.brief, await service.marketing_department_id())
        body = await service.generate_body(
            args.brief, args.channel, [h.content for h in hits], get_gateway()
        )
        draft = await service.create(ctx.user.id, args.channel, args.title or args.brief[:60], body)
        return {
            "draft_id": str(draft.id),
            "body": draft.body,
            "body_hash": service.body_hash(draft.body),
            "violations": draft.validation["violations"],
        }


class DraftRef(BaseModel):
    draft_id: uuid.UUID


class ValidateDraft(Tool):
    name: ClassVar[str] = "validate_draft"
    description: ClassVar[str] = "Kiểm tra bài nháp theo luật thương hiệu (vị trí từng lỗi)."
    InputModel: ClassVar[type[BaseModel]] = DraftRef
    risk = "read"
    permission: ClassVar[str] = "draft:create"

    async def resource(self, ctx: ToolContext, args: BaseModel) -> Resource | None:
        assert isinstance(args, DraftRef)
        draft = await _draft(args.draft_id)
        return await _scope("draft", draft.author_id, draft.id)

    async def run(self, ctx: ToolContext, args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, DraftRef)
        draft = await _draft(args.draft_id)
        violations = brand.as_dicts(brand.validate(draft.body, draft.channel))
        return {
            "draft_id": str(draft.id),
            "violations": violations,
            "ok": not violations,
            "body_hash": service.body_hash(draft.body),
        }


class HashedRef(BaseModel):
    draft_id: uuid.UUID
    body_hash: str = HASH


class SubmitDraft(Tool):
    name: ClassVar[str] = "submit_draft"
    description: ClassVar[str] = "Gửi bài nháp (không còn vi phạm) cho quản lý duyệt."
    InputModel: ClassVar[type[BaseModel]] = HashedRef
    risk = "write"
    permission: ClassVar[str] = "draft:create"

    async def resource(self, ctx: ToolContext, args: BaseModel) -> Resource | None:
        assert isinstance(args, HashedRef)
        draft = await _draft(args.draft_id)
        return await _scope("draft", draft.author_id, draft.id)

    async def prepare(self, ctx: ToolContext, args: BaseModel) -> str:
        assert isinstance(args, HashedRef)
        draft = await _draft(args.draft_id)
        if draft.author_id != ctx.user.id:
            raise ToolInputError("Chỉ tác giả được gửi bài.")
        if not draft.validation.get("ok"):
            raise ToolInputError("Còn vi phạm luật thương hiệu; hãy sửa trước.")
        if service.body_hash(draft.body) != args.body_hash:
            raise ToolInputError("Nội dung đã đổi; hãy xem lại.")
        return f"Gửi bài “{draft.title}” ({draft.channel}) cho quản lý duyệt."

    async def run(self, ctx: ToolContext, args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, HashedRef)
        try:
            await service.submit(args.draft_id, ctx.user.id, args.body_hash)
        except service.DraftError as exc:
            raise ToolInputError(str(exc)) from exc
        return {"summary": "Đã gửi bài cho quản lý duyệt."}


class DecideIn(HashedRef):
    note: str = Field(default="", max_length=200)


class ApproveDraft(Tool):
    name: ClassVar[str] = "approve_draft"
    description: ClassVar[str] = "Duyệt đúng nội dung bài đã gửi (gắn với hash nội dung)."
    InputModel: ClassVar[type[BaseModel]] = DecideIn
    risk = "write"
    permission: ClassVar[str] = "draft:approve"

    async def resource(self, ctx: ToolContext, args: BaseModel) -> Resource | None:
        assert isinstance(args, DecideIn)
        return await _scope("draft", None, args.draft_id)  # authorship never grants approval

    async def prepare(self, ctx: ToolContext, args: BaseModel) -> str:
        assert isinstance(args, DecideIn)
        draft = await _draft(args.draft_id)
        if draft.status != "submitted":
            raise ToolInputError("Bài chưa được gửi duyệt.")
        if draft.author_id == ctx.user.id:
            raise ToolInputError("Không thể tự duyệt bài của mình.")
        if service.body_hash(draft.body) != args.body_hash:
            raise ToolInputError("Nội dung đã đổi; hãy mở lại bài.")
        preview = draft.body if len(draft.body) <= 300 else draft.body[:300] + "…"
        return f"Duyệt bài “{draft.title}” ({draft.channel}):\n{preview}"

    async def run(self, ctx: ToolContext, args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, DecideIn)
        try:
            await service.decide(
                args.draft_id, ctx.user.id, args.body_hash, approve=True, note=args.note
            )
        except service.DraftError as exc:
            raise ToolInputError(str(exc)) from exc
        return {"summary": "Đã duyệt bài."}


class ScheduleIn(BaseModel):
    draft_id: uuid.UUID
    publish_at: datetime


class SchedulePost(Tool):
    name: ClassVar[str] = "schedule_post"
    description: ClassVar[str] = "Lên lịch đăng bài đã duyệt lên kênh sandbox."
    InputModel: ClassVar[type[BaseModel]] = ScheduleIn
    risk = "write"
    permission: ClassVar[str] = "draft:approve"

    async def resource(self, ctx: ToolContext, args: BaseModel) -> Resource | None:
        assert isinstance(args, ScheduleIn)
        return await _scope("draft", None, args.draft_id)

    async def prepare(self, ctx: ToolContext, args: BaseModel) -> str:
        assert isinstance(args, ScheduleIn)
        draft = await _draft(args.draft_id)
        if draft.status != "approved":
            raise ToolInputError("Chỉ lên lịch được bài đã duyệt.")
        return f"Đăng bài “{draft.title}” lên sandbox {draft.channel} lúc {args.publish_at:%d/%m/%Y %H:%M %Z}."

    async def run(self, ctx: ToolContext, args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, ScheduleIn)
        try:
            draft = await service.schedule(args.draft_id, ctx.user.id, args.publish_at)
        except service.DraftError as exc:
            raise ToolInputError(str(exc)) from exc
        return {"summary": "Đã lên lịch.", "scheduled_at": draft.scheduled_at}


class AnalyzeIn(BaseModel):
    upload_id: uuid.UUID


class AnalyzeCampaignCsv(Tool):
    name: ClassVar[str] = "analyze_campaign_csv"
    description: ClassVar[str] = (
        "Phân tích số liệu chiến dịch đã tải lên: CTR, CPC, CPA, ROAS, so với kỳ trước."
    )
    InputModel: ClassVar[type[BaseModel]] = AnalyzeIn
    risk = "read"
    permission: ClassVar[str] = "metrics:upload"

    async def resource(self, ctx: ToolContext, args: BaseModel) -> Resource | None:
        return await _scope("campaign_metrics")

    async def run(self, ctx: ToolContext, args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, AnalyzeIn)
        async with get_sessionmaker()() as session:
            rows = (
                await session.scalars(
                    select(CampaignMetric).where(CampaignMetric.upload_id == args.upload_id)
                )
            ).all()
        if not rows:
            raise ToolInputError("Không tìm thấy dữ liệu đã tải lên.")
        report = analytics.analyse(
            [
                analytics.Row(
                    r.campaign,
                    r.channel,
                    r.date,
                    r.impressions,
                    r.clicks,
                    r.cost,
                    r.conversions,
                    r.revenue,
                )
                for r in rows
            ]
        ).as_json()
        text, source = await analytics.narrative(report, get_gateway())
        return {"report": report, "narrative": text, "narrative_source": source}


def register() -> None:
    for tool in (
        DraftPost(),
        ValidateDraft(),
        SubmitDraft(),
        ApproveDraft(),
        SchedulePost(),
        AnalyzeCampaignCsv(),
    ):
        registry.register(tool)
