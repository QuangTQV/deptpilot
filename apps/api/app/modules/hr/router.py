"""HR dashboard API: leave requests, policy documents, review items, sensitive demo."""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import select

from app.auth.deps import CurrentUser, enforce, require
from app.core import audit, pagination
from app.core.crypto import decrypt_text
from app.core.errors import AppError
from app.db.models import User
from app.db.session import get_sessionmaker
from app.llm.gateway import get_gateway
from app.llm.types import Block, ChatRequest, Message
from app.modules.hr import service
from app.modules.hr.models import Employee, LeaveRequest
from app.modules.hr.rules import LeaveRuleError
from app.rag import service as rag
from app.rag.chunking import parse
from app.rag.models import Document, ReviewItem
from app.rbac.policy import Principal, Resource

router = APIRouter(prefix="/hr", tags=["hr"])
MAX_UPLOAD = 5 * 1024 * 1024


class LeaveOut(BaseModel):
    id: uuid.UUID
    employee: str
    type: str
    start_date: date
    end_date: date
    days: str
    reason: str
    status: str


@router.get("/leaves")
async def list_leaves(
    user: CurrentUser,
    status: Annotated[str | None, Query(max_length=24)] = None,
    before: Annotated[str | None, Query(max_length=80, description="Keyset cursor")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, object]:
    """HR staff see all leave requests (HR-owned records); everyone else only their own."""
    async with get_sessionmaker()() as session:
        dept = await service.hr_department_id(session)
        scope = Resource("leave_requests", department_id=dept)
        query = (
            select(LeaveRequest, User.name)
            .join(Employee, Employee.id == LeaveRequest.employee_id)
            .join(User, User.id == Employee.user_id)
        )
        query = pagination.apply(query, LeaveRequest.created_at, LeaveRequest.id, before, limit)
        from app.rbac.policy import authorize

        if not authorize(user, "leave:approve", scope).allow:
            await enforce(user, "leave:read_own")
            query = query.where(Employee.user_id == user.id)
        if status:
            query = query.where(LeaveRequest.status == status)
        rows = (await session.execute(query)).all()
    items = [
        LeaveOut(
            id=r.id,
            employee=name,
            type=r.type,
            start_date=r.start_date,
            end_date=r.end_date,
            days=str(r.days),
            reason=r.reason,
            status=r.status,
        )
        for r, name in rows
    ]
    last = rows[-1][0] if len(rows) == limit else None
    return {
        "items": items,
        "next_cursor": pagination.encode(last.created_at, last.id) if last else None,
    }


async def _decide(leave_id: uuid.UUID, user: Principal, approve: bool) -> dict[str, str]:
    async with get_sessionmaker()() as session:
        owner = await service.owner_user_id(session, leave_id)
        dept = await service.hr_department_id(session)
    if owner is None:
        raise AppError("not_found", "Leave request not found", 404)
    # Ownership must not grant approval: check the department scope without the owner.
    await enforce(
        user, "leave:approve", Resource("leave_request", department_id=dept, id=str(leave_id))
    )
    try:
        request = await service.decide(leave_id, user.id, approve)
    except LeaveRuleError as exc:
        raise AppError(exc.code, str(exc), 409) from exc
    return {"status": request.status}


@router.post("/leaves/{leave_id}/approve")
async def approve_leave(leave_id: uuid.UUID, user: CurrentUser) -> dict[str, str]:
    return await _decide(leave_id, user, True)


@router.post("/leaves/{leave_id}/reject")
async def reject_leave(leave_id: uuid.UUID, user: CurrentUser) -> dict[str, str]:
    return await _decide(leave_id, user, False)


class DocumentOut(BaseModel):
    id: uuid.UUID
    title: str
    topic: str
    version: int
    status: str
    effective_from: date | None


@router.get("/documents")
async def list_documents(
    user: Annotated[Principal, Depends(require("policy:read"))],
) -> list[DocumentOut]:
    async with get_sessionmaker()() as session:
        dept = await service.hr_department_id(session)
        statuses = ["active", "conflict_review"]
        from app.rbac.policy import authorize

        if authorize(user, "policy:manage", Resource("document", department_id=dept)).allow:
            statuses += ["draft", "superseded"]
        docs = (
            await session.scalars(
                select(Document)
                .where(Document.department_id == dept, Document.status.in_(statuses))
                .order_by(Document.topic, Document.version.desc())
            )
        ).all()
    return [
        DocumentOut(
            id=d.id,
            title=d.title,
            topic=d.topic,
            version=d.version,
            status=d.status,
            effective_from=d.effective_from,
        )
        for d in docs
    ]


@router.post("/documents", status_code=201)
async def upload_document(
    user: CurrentUser,
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form(min_length=1, max_length=255)],
    topic: Annotated[str, Form(min_length=1, max_length=64, pattern=r"^[a-z0-9_]+$")],
    effective_from: Annotated[date | None, Form()] = None,
) -> dict[str, str]:
    async with get_sessionmaker()() as session:
        dept = await service.hr_department_id(session)
    await enforce(user, "policy:manage", Resource("document", department_id=dept))
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise AppError("too_large", "File larger than 5 MB", 413)
    name = file.filename or "upload.md"
    if not name.lower().endswith((".md", ".txt", ".pdf", ".docx")):
        raise AppError("unsupported_type", "Use .md, .txt, .pdf or .docx", 415)
    document = await rag.ingest(
        department_id=dept,
        title=title,
        topic=topic,
        source_key=f"{topic}/{name}",
        parsed=parse(name, data),
        effective_from=effective_from,
        actor_id=user.id,
    )
    return {"id": str(document.id), "status": document.status}


@router.post("/documents/{document_id}/activate")
async def activate_document(document_id: uuid.UUID, user: CurrentUser) -> dict[str, object]:
    async with get_sessionmaker()() as session:
        document = await session.get(Document, document_id)
    if document is None:
        raise AppError("not_found", "Document not found", 404)
    await enforce(
        user,
        "policy:manage",
        Resource("document", department_id=document.department_id, id=str(document_id)),
    )
    conflicts = await rag.activate(document_id, user.id)
    return {"status": "conflict_review" if conflicts else "active", "conflicting_keys": conflicts}


@router.get("/review-items")
async def review_items(
    user: Annotated[Principal, Depends(require("policy:manage"))],
) -> list[dict[str, object]]:
    async with get_sessionmaker()() as session:
        dept = await service.hr_department_id(session)
        await enforce(user, "policy:manage", Resource("review_items", department_id=dept))
        items = (
            await session.scalars(
                select(ReviewItem)
                .where(ReviewItem.department_id == dept, ReviewItem.status == "open")
                .order_by(ReviewItem.created_at)
            )
        ).all()
    return [{"id": str(i.id), "kind": i.kind, "details": i.details} for i in items]


@router.get("/employees/{employee_id}/sensitive-summary")
async def sensitive_summary(
    employee_id: uuid.UUID,
    admin: Annotated[Principal, Depends(require("user:admin"))],
) -> dict[str, str]:
    """Admin-only demonstration that sensitive fields are encrypted at rest and that any
    LLM call including them is routed to a local provider (S7)."""
    async with get_sessionmaker()() as session:
        employee = await session.get(Employee, employee_id)
    if employee is None or employee.salary_encrypted is None:
        raise AppError("not_found", "Employee not found", 404)
    salary = decrypt_text(employee.salary_encrypted)
    await audit.record(
        "sensitive.read",
        actor_id=admin.id,
        resource_type="employee",
        resource_id=str(employee_id),
        decision="allow",
        details={"fields": ["salary"]},
    )
    response = await get_gateway().chat(
        "report_narrative",
        ChatRequest(
            messages=[
                Message(
                    "user",
                    [
                        Block(
                            type="text",
                            text=f"Viết một câu nhận xét về mức lương {salary} VND/tháng.",
                        )
                    ],
                )
            ]
        ),
        sensitivity="sensitive",
    )
    return {"summary": "".join(b.text or "" for b in response.content if b.type == "text")}
