"""HR tools (spec 5)."""

import uuid
from datetime import date
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, Field

from app.db.session import get_sessionmaker
from app.llm.gateway import get_gateway
from app.modules.hr import service
from app.modules.hr.models import LeaveRequest
from app.modules.hr.rules import LeaveRuleError
from app.rag.service import answer
from app.rbac.policy import Resource
from app.tools.base import Tool, ToolContext, ToolInputError
from app.tools.registry import registry

LeaveType = Literal["annual", "sick", "unpaid"]


def today() -> date:
    return date.today()


async def _hr_resource(owner_id: uuid.UUID | None, kind: str = "leave") -> Resource:
    async with get_sessionmaker()() as session:
        dept = await service.hr_department_id(session)
    return Resource(kind, department_id=dept, owner_id=owner_id)


class NoArgs(BaseModel):
    year: int | None = Field(default=None, ge=2000, le=2100)


class GetLeaveBalance(Tool):
    name: ClassVar[str] = "get_leave_balance"
    description: ClassVar[str] = "Số ngày phép còn lại của chính người hỏi, theo loại nghỉ."
    InputModel: ClassVar[type[BaseModel]] = NoArgs
    risk = "read"
    permission: ClassVar[str] = "leave:read_own"

    async def resource(self, ctx: ToolContext, args: BaseModel) -> Resource | None:
        return await _hr_resource(ctx.user.id)

    async def run(self, ctx: ToolContext, args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, NoArgs)
        year = args.year or today().year
        async with get_sessionmaker()() as session:
            employee = await service.employee_for(session, ctx.user.id)
            if employee is None:
                raise ToolInputError("Không có hồ sơ nhân sự cho người dùng này.")
            return {
                "year": year,
                "available_days": await service.balances(session, employee.id, year),
            }


class LeaveIn(BaseModel):
    type: LeaveType = "annual"
    start_date: date
    end_date: date
    reason: str = Field(min_length=1, max_length=500)


class RequestLeave(Tool):
    name: ClassVar[str] = "request_leave"
    description: ClassVar[str] = (
        "Tạo đơn nghỉ cho chính người hỏi. Hệ thống kiểm tra ngày, số dư, trùng lịch; "
        "người hỏi phải xác nhận trước khi đơn được gửi HR."
    )
    InputModel: ClassVar[type[BaseModel]] = LeaveIn
    risk = "write"
    permission: ClassVar[str] = "leave:create"

    async def resource(self, ctx: ToolContext, args: BaseModel) -> Resource | None:
        return await _hr_resource(ctx.user.id)

    async def prepare(self, ctx: ToolContext, args: BaseModel) -> str:
        assert isinstance(args, LeaveIn)
        async with get_sessionmaker()() as session:
            employee = await service.employee_for(session, ctx.user.id)
            if employee is None:
                raise ToolInputError("Không có hồ sơ nhân sự cho người dùng này.")
            try:
                days = await service.check_request(
                    session, employee, args.type, args.start_date, args.end_date, today()
                )
            except LeaveRuleError as exc:
                raise ToolInputError(f"{exc.code}: {exc}") from exc
        return (
            f"Gửi đơn nghỉ {args.type} từ {args.start_date:%d/%m/%Y} đến "
            f"{args.end_date:%d/%m/%Y} ({days} ngày làm việc). Lý do: {args.reason}"
        )

    async def run(self, ctx: ToolContext, args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, LeaveIn)
        try:
            request = await service.submit(
                ctx.user.id, args.type, args.start_date, args.end_date, args.reason, today()
            )
        except LeaveRuleError as exc:
            raise ToolInputError(str(exc)) from exc
        return {"summary": f"Đã gửi đơn nghỉ ({request.days} ngày) cho HR.", "id": str(request.id)}


class CancelIn(BaseModel):
    leave_id: uuid.UUID


class CancelLeave(Tool):
    name: ClassVar[str] = "cancel_leave"
    description: ClassVar[str] = "Hủy một đơn nghỉ của chính người hỏi (cần xác nhận)."
    InputModel: ClassVar[type[BaseModel]] = CancelIn
    risk = "write"
    permission: ClassVar[str] = "leave:cancel_own"

    async def resource(self, ctx: ToolContext, args: BaseModel) -> Resource | None:
        assert isinstance(args, CancelIn)
        async with get_sessionmaker()() as session:
            owner = await service.owner_user_id(session, args.leave_id)
        return await _hr_resource(owner, "leave_request")

    async def prepare(self, ctx: ToolContext, args: BaseModel) -> str:
        assert isinstance(args, CancelIn)
        async with get_sessionmaker()() as session:
            request = await session.get(LeaveRequest, args.leave_id)
        if request is None or request.status not in ("submitted", "approved"):
            raise ToolInputError("Đơn này không thể hủy.")
        return f"Hủy đơn nghỉ {request.start_date:%d/%m/%Y}–{request.end_date:%d/%m/%Y}."

    async def run(self, ctx: ToolContext, args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, CancelIn)
        try:
            await service.cancel(ctx.user.id, args.leave_id, today())
        except LeaveRuleError as exc:
            raise ToolInputError(str(exc)) from exc
        return {"summary": "Đã hủy đơn nghỉ."}


class ListPending(BaseModel):
    limit: int = Field(default=20, ge=1, le=100)


class ListPendingLeaves(Tool):
    name: ClassVar[str] = "list_pending_leaves"
    description: ClassVar[str] = "Danh sách đơn nghỉ đang chờ HR duyệt (chỉ HR)."
    InputModel: ClassVar[type[BaseModel]] = ListPending
    risk = "read"
    permission: ClassVar[str] = "leave:approve"

    async def resource(self, ctx: ToolContext, args: BaseModel) -> Resource | None:
        return await _hr_resource(None, "leave_requests")

    async def run(self, ctx: ToolContext, args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, ListPending)
        async with get_sessionmaker()() as session:
            return {"pending": await service.pending(session, args.limit)}


class PolicyQuestion(BaseModel):
    question: str = Field(min_length=2, max_length=500)


class SearchPolicies(Tool):
    name: ClassVar[str] = "search_policies"
    description: ClassVar[str] = (
        "Tra quy định nhân sự trong tài liệu HR đang có hiệu lực; trả lời kèm trích dẫn."
    )
    InputModel: ClassVar[type[BaseModel]] = PolicyQuestion
    risk = "read"
    permission: ClassVar[str] = "policy:read"

    async def run(self, ctx: ToolContext, args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, PolicyQuestion)
        async with get_sessionmaker()() as session:
            dept = await service.hr_department_id(session)
        result = await answer(args.question, dept, get_gateway())
        return {"answer": result.text, "status": result.status, "citations": result.citations}


def register() -> None:
    for tool in (
        GetLeaveBalance(),
        RequestLeave(),
        CancelLeave(),
        ListPendingLeaves(),
        SearchPolicies(),
    ):
        registry.register(tool)
