"""Request dependencies. Every non-public route depends on ``current_user`` or ``require``.

Functions marked ``__authz__`` are what the route-enumeration test looks for.
"""

import uuid
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import Cookie, Depends
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.sessions import COOKIE_NAME, get_redis, session_user_id
from app.core.errors import AppError
from app.db.models import Department, User
from app.db.session import get_session
from app.rbac.guard import check
from app.rbac.policy import Principal, Resource

SessionDep = Annotated[AsyncSession, Depends(get_session)]
RedisDep = Annotated[Redis, Depends(get_redis)]


async def load_principal(session: AsyncSession, user_id: uuid.UUID) -> Principal | None:
    row = (
        await session.execute(
            select(User, Department.name)
            .join(Department, Department.id == User.department_id)
            .where(User.id == user_id)
        )
    ).first()
    if row is None:
        return None
    user, dept = row
    return Principal(user.id, user.department_id, dept, user.role.value, user.is_active)


def _mark(fn: Callable[..., Any]) -> Callable[..., Any]:
    fn.__authz__ = True  # type: ignore[attr-defined]
    return fn


@_mark
async def current_user(
    session: SessionDep,
    redis: RedisDep,
    dp_session: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
) -> Principal:
    if not dp_session:
        raise AppError("unauthenticated", "Login required", 401)
    user_id = await session_user_id(redis, dp_session)
    principal = await load_principal(session, user_id) if user_id else None
    if principal is None or not principal.is_active:
        raise AppError("unauthenticated", "Login required", 401)
    return principal


CurrentUser = Annotated[Principal, Depends(current_user)]


def require(permission: str) -> Callable[[Principal], Awaitable[Principal]]:
    @_mark
    async def dependency(user: CurrentUser) -> Principal:
        await enforce(user, permission)
        return user

    return dependency


async def enforce(user: Principal, permission: str, resource: Resource | None = None) -> None:
    decision = await check(user, permission, resource)
    if not decision.allow:
        raise AppError("forbidden", "You do not have access to this resource", 403)
