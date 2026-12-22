"""Shared fixtures.

DB tests run against a real PostgreSQL (``TEST_DATABASE_URL``, default: the Compose
database on port 5434, database ``deptpilot_test``). They are skipped when it is
unreachable. Redis is replaced by fakeredis.
"""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Iterator

import pytest
from cryptography.fernet import Fernet

os.environ.setdefault(
    "TEST_DATABASE_URL", "postgresql+asyncpg://deptpilot:deptpilot@localhost:5434/deptpilot_test"
)
os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
os.environ.setdefault("FIELD_ENCRYPTION_KEY", Fernet.generate_key().decode())
os.environ.setdefault("CODE_HMAC_KEY", "test-code-hmac-key")
os.environ["COOKIE_SECURE"] = "false"
os.environ["APP_ENV"] = "test"

import fakeredis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.auth.passwords import hash_password
from app.auth.sessions import get_redis
from app.main import create_app

PASSWORD = "correct-horse-battery-staple"
_DB_STATE: dict[str, bool] = {}


def _admin_url(url: str) -> tuple[str, str]:
    base, name = url.rsplit("/", 1)
    return base + "/postgres", name


async def _prepare_database() -> bool:
    url = os.environ["TEST_DATABASE_URL"]
    admin_url, name = _admin_url(url)
    try:
        engine = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
        async with engine.connect() as conn:
            exists = await conn.scalar(
                text("SELECT 1 FROM pg_database WHERE datname=:n"), {"n": name}
            )
            if exists:
                await conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
            await conn.execute(text(f'CREATE DATABASE "{name}"'))
        await engine.dispose()
    except OSError:
        return False
    from alembic import command
    from alembic.config import Config

    here = os.path.dirname(os.path.dirname(__file__))
    cfg = Config(os.path.join(here, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(here, "alembic"))
    await asyncio.to_thread(command.upgrade, cfg, "head")
    return True


@pytest.fixture(scope="session")
def database() -> bool:
    if "ok" not in _DB_STATE:
        _DB_STATE["ok"] = asyncio.run(_prepare_database())
    if not _DB_STATE["ok"]:
        if os.environ.get("TESTS_REQUIRE_DB") == "1":
            pytest.fail("PostgreSQL for tests is not reachable (TESTS_REQUIRE_DB=1)")
        pytest.skip("PostgreSQL for tests is not reachable")
    return True


@pytest.fixture
def db(database: bool) -> Iterator[None]:
    """Fresh data per test (audit_logs cannot be truncated: it keeps growing, by design)."""
    yield
    from app.db.session import get_engine

    async def _clean() -> None:
        async with get_engine().begin() as conn:
            tables = await conn.scalars(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname='public' "
                    "AND tablename NOT IN ('alembic_version','audit_logs','departments')"
                )
            )
            names = list(tables)
            if names:
                await conn.execute(text("TRUNCATE " + ", ".join(names) + " CASCADE"))
        await get_engine().dispose()

    asyncio.run(_clean())


@pytest.fixture
def redis() -> fakeredis.FakeAsyncRedis:
    return fakeredis.FakeAsyncRedis(decode_responses=True)


@pytest.fixture
def app(redis: fakeredis.FakeAsyncRedis) -> FastAPI:
    # Built per test so the log handler writes to the stream pytest is capturing.
    application = create_app()

    async def _redis() -> AsyncIterator[fakeredis.FakeAsyncRedis]:
        yield redis

    application.dependency_overrides[get_redis] = _redis
    return application


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


async def _make_user(department: str, role: str, email: str) -> uuid.UUID:
    from app.db.session import get_engine

    async with get_engine().begin() as conn:
        dept_id = await conn.scalar(
            text(
                "INSERT INTO departments(name) VALUES (:d) ON CONFLICT (name) DO UPDATE "
                "SET name=EXCLUDED.name RETURNING id"
            ),
            {"d": department},
        )
        user_id = await conn.scalar(
            text(
                "INSERT INTO users(email,name,password_hash,department_id,role) "
                "VALUES (:e,:n,:p,:d,:r) RETURNING id"
            ),
            {"e": email, "n": email.split("@")[0], "p": _HASH, "d": dept_id, "r": role},
        )
    await get_engine().dispose()
    return uuid.UUID(str(user_id))


_HASH = hash_password(PASSWORD)


@pytest.fixture
def make_user(db: None):
    def factory(department: str, role: str, email: str | None = None) -> uuid.UUID:
        email = email or f"{department.lower()}-{role}-{uuid.uuid4().hex[:6]}@example.com"
        return asyncio.run(_make_user(department, role, email))

    return factory


def login(client: TestClient, email: str, password: str = PASSWORD) -> None:
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 204, response.text
