"""Server-side sessions and login rate limiting in Redis."""

import secrets
import uuid
from collections.abc import AsyncIterator
from functools import lru_cache

from redis.asyncio import Redis

from app.core.config import get_settings
from app.core.crypto import sha256_hex

COOKIE_NAME = "dp_session"


@lru_cache
def _redis() -> Redis:
    return Redis.from_url(get_settings().redis_url, decode_responses=True)


async def get_redis() -> AsyncIterator[Redis]:
    yield _redis()


def _session_key(token: str) -> str:
    return "session:" + sha256_hex(token)


async def create_session(redis: Redis, user_id: uuid.UUID) -> str:
    token = secrets.token_urlsafe(32)
    await redis.set(_session_key(token), str(user_id), ex=get_settings().session_ttl_s)
    return token


async def session_user_id(redis: Redis, token: str) -> uuid.UUID | None:
    value = await redis.get(_session_key(token))
    return uuid.UUID(str(value)) if value else None


async def delete_session(redis: Redis, token: str) -> None:
    await redis.delete(_session_key(token))


async def login_allowed(redis: Redis, email: str) -> bool:
    """Fixed-window counter per email: at most N attempts per window."""
    settings = get_settings()
    key = "login:" + sha256_hex(email.strip().lower())
    attempts = await redis.incr(key)
    if attempts == 1:
        await redis.expire(key, settings.login_window_s)
    return attempts <= settings.login_max_attempts


async def reset_login_attempts(redis: Redis, email: str) -> None:
    await redis.delete("login:" + sha256_hex(email.strip().lower()))
