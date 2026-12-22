"""HR leave workflow (spec 5)."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit
from app.core.notify import notify_user
from app.db.models import Department, User
from app.db.session import get_sessionmaker
from app.modules.hr.models import Employee, LeaveBalance, LeaveRequest
from app.modules.hr.rules import Existing, LeaveRuleError, config, validate

OPEN_STATUSES = ("submitted", "pending_confirmation")


async def hr_department_id(session: AsyncSession) -> uuid.UUID:
    dept_id = await session.scalar(select(Department.id).where(Department.name == "HR"))
    assert dept_id is not None, "HR department missing (migration 0002 seeds it)"
    return dept_id


async def employee_for(session: AsyncSession, user_id: uuid.UUID) -> Employee | None:
    return await session.scalar(select(Employee).where(Employee.user_id == user_id))


async def available(
    session: AsyncSession, employee_id: uuid.UUID, type_: str, year: int
) -> Decimal:
    balance = await session.scalar(
        select(LeaveBalance).where(
            LeaveBalance.employee_id == employee_id,
            LeaveBalance.year == year,
            LeaveBalance.type == type_,
        )
    )
    entitled = (
        balance.entitled_days
        if balance
        else Decimal(str(config()["default_entitlement"].get(type_, 0)))
    )
    used = balance.used_days if balance else Decimal(0)
    pending = await session.scalar(
        select(func.coalesce(func.sum(LeaveRequest.days), 0)).where(
            LeaveRequest.employee_id == employee_id,
            LeaveRequest.type == type_,
            LeaveRequest.status.in_(OPEN_STATUSES),
            func.extract("year", LeaveRequest.start_date) == year,
        )
    )
    return Decimal(entitled) - Decimal(used) - Decimal(pending or 0)


async def balances(session: AsyncSession, employee_id: uuid.UUID, year: int) -> dict[str, str]:
    return {t: str(await available(session, employee_id, t, year)) for t in config()["leave_types"]}


async def check_request(
    session: AsyncSession, employee: Employee, type_: str, start: date, end: date, today: date
) -> Decimal:
    existing = [
        Existing(r.start_date, r.end_date, r.status)
        for r in (
            await session.scalars(
                select(LeaveRequest).where(LeaveRequest.employee_id == employee.id)
            )
        ).all()
    ]
    return validate(
        type_=type_,
        start=start,
        end=end,
        today=today,
        available_days=await available(session, employee.id, type_, start.year),
        existing=existing,
    )


async def submit(
    user_id: uuid.UUID, type_: str, start: date, end: date, reason: str, today: date
) -> LeaveRequest:
    """Runs after the requester confirmed. Re-checks everything, then stores ``submitted``."""
    async with get_sessionmaker()() as session, session.begin():
        employee = await employee_for(session, user_id)
        if employee is None:
            raise LeaveRuleError("no_employee", "Không có hồ sơ nhân sự.")
        # Serialise this employee's leave changes so two confirmations cannot both pass.
        await session.execute(select(Employee).where(Employee.id == employee.id).with_for_update())
        days = await check_request(session, employee, type_, start, end, today)
        request = LeaveRequest(
            employee_id=employee.id,
            type=type_,
            start_date=start,
            end_date=end,
            days=days,
            reason=reason,
            status="submitted",
        )
        session.add(request)
    return request


async def cancel(user_id: uuid.UUID, leave_id: uuid.UUID, today: date) -> LeaveRequest:
    async with get_sessionmaker()() as session, session.begin():
        request = await session.get(LeaveRequest, leave_id, with_for_update=True)
        employee = await employee_for(session, user_id)
        if request is None or employee is None or request.employee_id != employee.id:
            raise LeaveRuleError("not_found", "Không tìm thấy đơn nghỉ.")
        if request.status not in ("submitted", "approved"):
            raise LeaveRuleError("not_cancellable", "Đơn này không thể hủy.")
        if request.start_date <= today:
            raise LeaveRuleError("already_started", "Không thể hủy đơn đã bắt đầu.")
        if request.status == "approved":
            await _adjust_used(session, request, -request.days)
        request.status = "cancelled"
    return request


async def _adjust_used(session: AsyncSession, request: LeaveRequest, delta: Decimal) -> None:
    balance = await session.scalar(
        select(LeaveBalance)
        .where(
            LeaveBalance.employee_id == request.employee_id,
            LeaveBalance.year == request.start_date.year,
            LeaveBalance.type == request.type,
        )
        .with_for_update()
    )
    if balance is None:
        balance = LeaveBalance(
            employee_id=request.employee_id,
            year=request.start_date.year,
            type=request.type,
            entitled_days=Decimal(str(config()["default_entitlement"].get(request.type, 0))),
            used_days=Decimal(0),
        )
        session.add(balance)
    balance.used_days = Decimal(balance.used_days) + delta


async def decide(leave_id: uuid.UUID, decider_id: uuid.UUID, approve: bool) -> LeaveRequest:
    """HR decision from the dashboard (a separate approval, audited, never by the agent)."""
    async with get_sessionmaker()() as session, session.begin():
        request = await session.get(LeaveRequest, leave_id, with_for_update=True)
        if request is None:
            raise LeaveRuleError("not_found", "Không tìm thấy đơn nghỉ.")
        employee = await session.get(Employee, request.employee_id)
        assert employee is not None
        if employee.user_id == decider_id:
            raise LeaveRuleError("self_approval", "Không thể tự duyệt đơn của mình.")
        if request.status != "submitted":
            raise LeaveRuleError("not_pending", "Đơn này đã được xử lý.")
        request.status = "approved" if approve else "rejected"
        request.decided_by = decider_id
        request.decided_at = datetime.now(UTC)
        if approve:
            await _adjust_used(session, request, request.days)
        owner_id = employee.user_id
    await audit.record(
        "leave.decide",
        actor_id=decider_id,
        resource_type="leave_request",
        resource_id=str(leave_id),
        decision=request.status,
        details={"days": str(request.days), "type": request.type},
    )
    verdict = "đã được duyệt" if approve else "bị từ chối"
    await notify_user(
        owner_id,
        f"Đơn nghỉ {request.type} {request.start_date:%d/%m/%Y}–{request.end_date:%d/%m/%Y} "
        f"({request.days} ngày) {verdict}.",
    )
    return request


async def owner_user_id(session: AsyncSession, leave_id: uuid.UUID) -> uuid.UUID | None:
    return await session.scalar(
        select(Employee.user_id)
        .join(LeaveRequest, LeaveRequest.employee_id == Employee.id)
        .where(LeaveRequest.id == leave_id)
    )


async def pending(session: AsyncSession, limit: int = 100) -> list[dict[str, str]]:
    rows = await session.execute(
        select(LeaveRequest, User.name)
        .join(Employee, Employee.id == LeaveRequest.employee_id)
        .join(User, User.id == Employee.user_id)
        .where(LeaveRequest.status == "submitted")
        .order_by(LeaveRequest.start_date)
        .limit(limit)
    )
    return [
        {
            "id": str(r.id),
            "employee": name,
            "type": r.type,
            "start": r.start_date.isoformat(),
            "end": r.end_date.isoformat(),
            "days": str(r.days),
        }
        for r, name in rows
    ]
