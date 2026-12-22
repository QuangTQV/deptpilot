"""Draft workflow (spec 7.2): draft → submitted → approved → scheduled → published.

An approval is bound to the sha256 of the exact body. Editing a submitted, approved or
scheduled draft drops the approval and returns it to ``draft``.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update

from app.core import audit
from app.core.crypto import sha256_hex
from app.db.models import Department
from app.db.session import get_sessionmaker
from app.llm.gateway import LLMGateway
from app.llm.types import Block, ChatRequest, Message
from app.modules.marketing import brand
from app.modules.marketing.models import ContentDraft, SandboxPost
from app.observability import metrics

MAX_SCHEDULE_AHEAD = timedelta(days=90)


class DraftError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def body_hash(body: str) -> str:
    return sha256_hex(body)


async def marketing_department_id() -> uuid.UUID:
    async with get_sessionmaker()() as session:
        dept = await session.scalar(select(Department.id).where(Department.name == "MARKETING"))
    assert dept is not None, "MARKETING department missing (migration 0002 seeds it)"
    return dept


def _validation(body: str, channel: str) -> dict[str, Any]:
    violations = brand.validate(body, channel)
    metrics.draft_validation_total.labels("violations" if violations else "clean").inc()
    return {"violations": brand.as_dicts(violations), "ok": not violations}


async def get(draft_id: uuid.UUID) -> ContentDraft:
    async with get_sessionmaker()() as session:
        draft = await session.get(ContentDraft, draft_id)
    if draft is None:
        raise DraftError("not_found", "Không tìm thấy bài nháp.")
    return draft


async def create(author_id: uuid.UUID, channel: str, title: str, body: str) -> ContentDraft:
    if channel not in brand.rules()["channels"]:
        raise DraftError("unknown_channel", f"Kênh không hỗ trợ: {channel}")
    async with get_sessionmaker()() as session, session.begin():
        draft = ContentDraft(
            author_id=author_id,
            channel=channel,
            title=title[:200],
            body=body,
            status="draft",
            validation=_validation(body, channel),
        )
        session.add(draft)
    await audit.record(
        "draft.create",
        actor_id=author_id,
        resource_type="draft",
        resource_id=str(draft.id),
        decision="allow",
        details={"channel": channel},
    )
    return draft


async def generate_body(brief: str, channel: str, context: list[str], gateway: LLMGateway) -> str:
    from app.agent.untrusted import UNTRUSTED_RULE, wrap

    rules = brand.rules()
    passages = "\n\n".join(wrap("doc:brand", c) for c in context[:5])
    prompt = (
        f"Viết một bài đăng {channel} bằng tiếng Việt theo yêu cầu: {brief}\n"
        f"Luật thương hiệu: tên sản phẩm viết đúng {rules['product_names']}; không dùng "
        f"{rules['banned_phrases']}; giới hạn {rules['channels'][channel]}. "
        f"Chỉ trả về nội dung bài. {UNTRUSTED_RULE}\n\nTài liệu thương hiệu:\n{passages}"
    )
    response = await gateway.chat(
        "marketing_draft",
        ChatRequest(messages=[Message("user", [Block(type="text", text=prompt)])]),
    )
    return "".join(b.text or "" for b in response.content if b.type == "text").strip()


async def edit(
    draft_id: uuid.UUID, editor_id: uuid.UUID, body: str, title: str | None = None
) -> ContentDraft:
    async with get_sessionmaker()() as session, session.begin():
        draft = await session.get(ContentDraft, draft_id, with_for_update=True)
        if draft is None:
            raise DraftError("not_found", "Không tìm thấy bài nháp.")
        if draft.author_id != editor_id:
            raise DraftError("not_author", "Chỉ tác giả được sửa bài.")
        if draft.status in ("published", "cancelled"):
            raise DraftError("locked", "Bài đã đăng hoặc đã hủy.")
        previous = draft.status
        draft.body = body
        if title is not None:
            draft.title = title[:200]
        draft.validation = _validation(body, draft.channel)
        if previous in ("submitted", "approved", "scheduled", "changes_requested"):
            draft.status = "draft"
            draft.approved_body_hash = None
            draft.approved_by = None
            draft.scheduled_at = None
    await audit.record(
        "draft.edit",
        actor_id=editor_id,
        resource_type="draft",
        resource_id=str(draft_id),
        decision="allow",
        details={"from_status": previous, "to_status": draft.status},
    )
    return draft


async def submit(draft_id: uuid.UUID, author_id: uuid.UUID, expected_hash: str) -> ContentDraft:
    async with get_sessionmaker()() as session, session.begin():
        draft = await session.get(ContentDraft, draft_id, with_for_update=True)
        if draft is None or draft.author_id != author_id:
            raise DraftError("not_found", "Không tìm thấy bài nháp.")
        if draft.status not in ("draft", "changes_requested"):
            raise DraftError("bad_status", "Bài không ở trạng thái nháp.")
        if body_hash(draft.body) != expected_hash:
            raise DraftError("changed", "Nội dung đã đổi; hãy xem lại trước khi gửi.")
        if not draft.validation.get("ok"):
            raise DraftError("violations", "Còn vi phạm luật thương hiệu.")
        draft.status = "submitted"
    await audit.record(
        "draft.submit",
        actor_id=author_id,
        resource_type="draft",
        resource_id=str(draft_id),
        decision="allow",
        details={},
    )
    return draft


async def decide(
    draft_id: uuid.UUID, manager_id: uuid.UUID, expected_hash: str, *, approve: bool, note: str = ""
) -> ContentDraft:
    async with get_sessionmaker()() as session, session.begin():
        draft = await session.get(ContentDraft, draft_id, with_for_update=True)
        if draft is None:
            raise DraftError("not_found", "Không tìm thấy bài nháp.")
        if draft.status != "submitted":
            raise DraftError("bad_status", "Bài chưa được gửi duyệt.")
        if draft.author_id == manager_id:
            raise DraftError("self_approval", "Không thể tự duyệt bài của mình.")
        if body_hash(draft.body) != expected_hash:
            raise DraftError("changed", "Nội dung đã đổi sau khi yêu cầu duyệt.")
        if approve:
            draft.status = "approved"
            draft.approved_body_hash = expected_hash
            draft.approved_by = manager_id
        else:
            draft.status = "changes_requested"
    await audit.record(
        "draft.decide",
        actor_id=manager_id,
        resource_type="draft",
        resource_id=str(draft_id),
        decision=draft.status,
        details={"note": note[:200]},
    )
    return draft


async def schedule(draft_id: uuid.UUID, manager_id: uuid.UUID, when: datetime) -> ContentDraft:
    now = datetime.now(UTC)
    if when.tzinfo is None:
        raise DraftError("naive_time", "Thời điểm cần có múi giờ.")
    if not now < when <= now + MAX_SCHEDULE_AHEAD:
        raise DraftError("bad_time", "Thời điểm đăng phải trong tương lai, tối đa 90 ngày.")
    async with get_sessionmaker()() as session, session.begin():
        draft = await session.get(ContentDraft, draft_id, with_for_update=True)
        if draft is None:
            raise DraftError("not_found", "Không tìm thấy bài nháp.")
        if draft.status != "approved" or draft.approved_body_hash != body_hash(draft.body):
            raise DraftError("not_approved", "Chỉ lên lịch được bài đã duyệt.")
        draft.status = "scheduled"
        draft.scheduled_at = when
    await audit.record(
        "draft.schedule",
        actor_id=manager_id,
        resource_type="draft",
        resource_id=str(draft_id),
        decision="allow",
        details={"scheduled_at": when.isoformat()},
    )
    return draft


async def publish_due(now: datetime | None = None) -> list[uuid.UUID]:
    """System job (beat): publish scheduled drafts whose time has come to the sandbox feed.
    The body must still match the approved hash; otherwise the post is withheld."""
    now = now or datetime.now(UTC)
    published: list[uuid.UUID] = []
    async with get_sessionmaker()() as session:
        due = list(
            (
                await session.scalars(
                    select(ContentDraft.id).where(
                        ContentDraft.status == "scheduled", ContentDraft.scheduled_at <= now
                    )
                )
            ).all()
        )
    for draft_id in due:
        async with get_sessionmaker()() as session, session.begin():
            claimed = await session.scalar(
                update(ContentDraft)
                .where(ContentDraft.id == draft_id, ContentDraft.status == "scheduled")
                .values(status="published", published_at=now)
                .returning(ContentDraft.id)
            )
            if claimed is None:
                continue
            draft = await session.get(ContentDraft, draft_id)
            assert draft is not None
            if draft.approved_body_hash != body_hash(draft.body):
                draft.status = "draft"  # tampered after approval: never publish
                draft.published_at = None
                outcome = "withheld"
            else:
                session.add(
                    SandboxPost(
                        channel=draft.channel, body=draft.body, published_at=now, draft_id=draft.id
                    )
                )
                outcome = "published"
        await audit.record(
            "draft.publish_sandbox",
            resource_type="draft",
            resource_id=str(draft_id),
            decision=outcome,
            details={},
        )
        if outcome == "published":
            published.append(draft_id)
    return published
