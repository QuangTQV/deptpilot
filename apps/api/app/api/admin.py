import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select

from app.auth.deps import SessionDep, require
from app.auth.passwords import hash_password
from app.core import audit
from app.core.audit import verify_chain
from app.core.errors import AppError
from app.db.models import AuditLog, Department, Role, User
from app.rbac.policy import Principal

router = APIRouter(tags=["admin"])


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    name: str
    department: str
    role: str
    is_active: bool
    telegram_linked: bool


class UserIn(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=12, max_length=256)
    department: str
    role: Role


@router.get("/users")
async def list_users(
    session: SessionDep,
    _: Annotated[Principal, Depends(require("user:admin"))],
) -> list[UserOut]:
    rows = await session.execute(
        select(User, Department.name).join(Department).order_by(User.email)
    )
    return [
        UserOut(
            id=u.id,
            email=u.email,
            name=u.name,
            department=d,
            role=u.role.value,
            is_active=u.is_active,
            telegram_linked=u.telegram_user_id is not None,
        )
        for u, d in rows
    ]


@router.post("/users", status_code=201)
async def create_user(
    body: UserIn,
    session: SessionDep,
    admin: Annotated[Principal, Depends(require("user:admin"))],
) -> dict[str, str]:
    dept = await session.scalar(select(Department).where(Department.name == body.department))
    if dept is None:
        raise AppError("unknown_department", "Unknown department", 422)
    user = User(
        email=body.email.lower(),
        name=body.name,
        password_hash=hash_password(body.password),
        department_id=dept.id,
        role=body.role,
    )
    session.add(user)
    await session.commit()
    await audit.record(
        "user.create",
        resource_type="user",
        resource_id=str(user.id),
        decision="allow",
        actor_id=admin.id,
        details={"role": body.role.value, "department": body.department},
    )
    return {"id": str(user.id)}


class AuditOut(BaseModel):
    id: int
    ts: str
    actor_id: uuid.UUID | None
    action: str
    resource_type: str
    resource_id: str | None
    decision: str
    details: dict[str, object]
    request_id: str | None


@router.get("/audit")
async def list_audit(
    session: SessionDep,
    user: Annotated[Principal, Depends(require("audit:read"))],
    before: Annotated[
        int | None, Query(description="Keyset cursor: entries with id < before")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    action: str | None = None,
) -> dict[str, object]:
    query = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if user.role != "admin":
        # Managers see entries made by people of their own department (S6).
        dept_users = select(User.id).where(User.department_id == user.department_id)
        query = query.where(AuditLog.actor_id.in_(dept_users))
    if before is not None:
        query = query.where(AuditLog.id < before)
    if action:
        query = query.where(AuditLog.action == action)
    rows = (await session.scalars(query)).all()
    items = [
        AuditOut(
            id=r.id,
            ts=r.ts.isoformat(),
            actor_id=r.actor_id,
            action=r.action,
            resource_type=r.resource_type,
            resource_id=r.resource_id,
            decision=r.decision,
            details=r.details,
            request_id=r.request_id,
        )
        for r in rows
    ]
    return {"items": items, "next_cursor": rows[-1].id if len(rows) == limit else None}


@router.get("/audit/verify")
async def verify_audit(
    session: SessionDep,
    _: Annotated[Principal, Depends(require("user:admin"))],
) -> dict[str, object]:
    report = await verify_chain(session)
    return {"ok": report.ok, "checked": report.checked, "first_break_id": report.first_break_id}
