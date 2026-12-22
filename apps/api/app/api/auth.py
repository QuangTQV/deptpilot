import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Cookie, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select

from app.auth.deps import CurrentUser, RedisDep, SessionDep
from app.auth.passwords import verify_password
from app.auth.sessions import (
    COOKIE_NAME,
    create_session,
    delete_session,
    login_allowed,
    reset_login_attempts,
)
from app.core import audit
from app.core.config import get_settings
from app.core.crypto import code_hash
from app.core.errors import AppError
from app.db.models import ChannelLinkCode, User

router = APIRouter(tags=["auth"])

LINK_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
LINK_CODE_TTL = timedelta(minutes=10)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class MeOut(BaseModel):
    id: str
    name: str
    email: str
    department: str
    role: str
    permissions: list[str]


@router.post("/auth/login", status_code=204)
async def login(body: LoginIn, response: Response, session: SessionDep, redis: RedisDep) -> None:
    if not await login_allowed(redis, body.email):
        await audit.record("login", resource_type="session", decision="rate_limited")
        raise AppError("rate_limited", "Too many attempts, try again later", 429)
    user = await session.scalar(select(User).where(User.email == body.email.lower()))
    ok = verify_password(user.password_hash if user else None, body.password)
    if not ok or user is None or not user.is_active:
        await audit.record(
            "login",
            resource_type="session",
            decision="deny",
            actor_id=user.id if user else None,
        )
        raise AppError("invalid_credentials", "Invalid email or password", 401)
    await reset_login_attempts(redis, body.email)
    token = await create_session(redis, user.id)
    await audit.record("login", resource_type="session", decision="allow", actor_id=user.id)
    settings = get_settings()
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=settings.session_ttl_s,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )


@router.post("/auth/logout", status_code=204)
async def logout(
    user: CurrentUser,
    response: Response,
    redis: RedisDep,
    dp_session: str | None = Cookie(default=None, alias=COOKIE_NAME),
) -> None:
    if dp_session:
        await delete_session(redis, dp_session)
    await audit.record("logout", resource_type="session", decision="allow", actor_id=user.id)
    response.delete_cookie(COOKIE_NAME)


@router.get("/me")
async def me(user: CurrentUser, session: SessionDep) -> MeOut:
    from app.db.models import User
    from app.rbac.policy import permissions_for

    row = await session.get(User, user.id)
    return MeOut(
        id=str(user.id),
        name=row.name if row else "",
        email=row.email if row else "",
        department=user.department,
        role=user.role,
        permissions=sorted(permissions_for(user.department, user.role)),
    )


@router.post("/me/link-code")
async def create_link_code(user: CurrentUser, session: SessionDep) -> dict[str, str]:
    """One-time code to link a Telegram account: hashed in DB, 10 minutes, single use."""
    code = "".join(secrets.choice(LINK_CODE_ALPHABET) for _ in range(8))
    expires = datetime.now(UTC) + LINK_CODE_TTL
    session.add(
        ChannelLinkCode(user_id=user.id, code_hash=code_hash(code, "link"), expires_at=expires)
    )
    await session.commit()
    await audit.record("link_code.create", resource_type="user", decision="allow", actor_id=user.id)
    return {"code": code, "expires_at": expires.isoformat()}
