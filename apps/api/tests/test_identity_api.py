"""Login, sessions, link codes, audit API and route-level authorisation (M1)."""

import asyncio

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.core.audit import verify_chain
from app.db.models import AuditLog
from app.db.session import get_engine, get_sessionmaker
from tests.conftest import PASSWORD, login

PUBLIC_ROUTES = {"/health", "/health/ready", "/auth/login", "/metrics", "/telegram/webhook"}


def _has_authz(dependant) -> bool:
    for dep in dependant.dependencies:
        if getattr(dep.call, "__authz__", False) or _has_authz(dep):
            return True
    return False


def test_every_non_public_route_has_an_authorisation_dependency(app: FastAPI) -> None:
    missing = [
        f"{sorted(r.methods or [])} {r.path}"
        for r in app.routes
        if isinstance(r, APIRoute) and r.path not in PUBLIC_ROUTES and not _has_authz(r.dependant)
    ]
    assert missing == []


def _audit(action: str) -> list[AuditLog]:
    async def q() -> list[AuditLog]:
        async with get_sessionmaker()() as s:
            rows = (await s.scalars(select(AuditLog).where(AuditLog.action == action))).all()
        await get_engine().dispose()
        return list(rows)

    return asyncio.run(q())


def test_login_sets_an_httponly_cookie_and_me_works(client: TestClient, make_user) -> None:
    make_user("HR", "employee", "an@example.com")
    response = client.post("/auth/login", json={"email": "an@example.com", "password": PASSWORD})
    assert response.status_code == 204
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie
    me = client.get("/me").json()
    assert me["department"] == "HR" and me["role"] == "employee"
    assert "leave:approve" not in me["permissions"]


def test_wrong_password_and_unknown_email_get_the_same_answer(
    client: TestClient, make_user
) -> None:
    make_user("HR", "employee", "bao@example.com")
    a = client.post("/auth/login", json={"email": "bao@example.com", "password": "nope"})
    b = client.post("/auth/login", json={"email": "who@example.com", "password": "nope"})
    assert a.status_code == b.status_code == 401
    assert a.json()["error"]["message"] == b.json()["error"]["message"]


def test_login_is_rate_limited(client: TestClient, make_user) -> None:
    make_user("HR", "employee", "chi@example.com")
    codes = [
        client.post("/auth/login", json={"email": "chi@example.com", "password": "x"}).status_code
        for _ in range(6)
    ]
    assert codes == [401] * 5 + [429]
    blocked = client.post("/auth/login", json={"email": "chi@example.com", "password": PASSWORD})
    assert blocked.status_code == 429


def test_logout_ends_the_session(client: TestClient, make_user) -> None:
    make_user("IT", "employee", "dung@example.com")
    login(client, "dung@example.com")
    assert client.post("/auth/logout").status_code == 204
    assert client.get("/me").status_code == 401


def test_link_code_is_stored_hashed(client: TestClient, make_user) -> None:
    make_user("IT", "employee", "em@example.com")
    login(client, "em@example.com")
    code = client.post("/me/link-code").json()["code"]
    assert len(code) == 8

    async def stored() -> list[str]:
        async with get_engine().connect() as c:
            rows = list(await c.scalars(text("SELECT code_hash FROM channel_link_codes")))
        await get_engine().dispose()
        return rows

    hashes = asyncio.run(stored())
    assert len(hashes) == 1 and code not in hashes[0]


def test_S6_admin_endpoints_deny_non_admins_and_the_denial_is_audited(
    client: TestClient, make_user
) -> None:
    user_id = make_user("ACCOUNTING", "manager", "giang@example.com")
    login(client, "giang@example.com")
    response = client.get("/users")
    assert response.status_code == 403
    denials = [a for a in _audit("authorize") if a.actor_id == user_id and a.decision == "deny"]
    assert denials and denials[-1].details == {
        "permission": "user:admin",
        "reason": "missing_permission",
    }
    assert denials[-1].request_id == response.headers["x-request-id"]


def test_S6_managers_see_only_their_department_audit(client: TestClient, make_user) -> None:
    hr = make_user("HR", "manager", "hanh@example.com")
    acc = make_user("ACCOUNTING", "employee", "khoa@example.com")
    login(client, "khoa@example.com")
    client.get("/me")
    login(client, "hanh@example.com")
    actors = {item["actor_id"] for item in client.get("/audit?limit=200").json()["items"]}
    assert str(hr) in actors and str(acc) not in actors


def test_admin_can_create_users_and_list_them(client: TestClient, make_user) -> None:
    make_user("IT", "admin", "root@example.com")
    login(client, "root@example.com")
    created = client.post(
        "/users",
        json={
            "email": "New@Example.com",
            "name": "New",
            "password": "a-long-password-123",
            "department": "MARKETING",
            "role": "staff",
        },
    )
    assert created.status_code == 201
    emails = [u["email"] for u in client.get("/users").json()]
    assert "new@example.com" in emails


def test_S5_audit_rows_cannot_be_updated_or_deleted(database: bool, make_user) -> None:
    from app.core import audit

    asyncio.run(audit.record("test.event", resource_type="test", decision="allow"))

    async def tamper(sql: str) -> None:
        async with get_engine().begin() as c:
            await c.execute(text(sql))

    for sql in (
        "UPDATE audit_logs SET decision='deny'",
        "DELETE FROM audit_logs",
        "TRUNCATE audit_logs",
    ):
        with pytest.raises(Exception, match="append-only"):
            asyncio.run(tamper(sql))
    asyncio.run(get_engine().dispose())


def test_S5_the_hash_chain_verifies_and_detects_a_forged_row(database: bool, make_user) -> None:
    from app.core import audit

    for i in range(3):
        asyncio.run(
            audit.record("test.chain", resource_type="test", decision="allow", details={"i": i})
        )

    async def verify() -> tuple[bool, int | None]:
        async with get_sessionmaker()() as s:
            report = await verify_chain(s)
        return report.ok, report.first_break_id

    ok, _ = asyncio.run(verify())
    assert ok

    async def forge() -> int:
        # Insert a row whose hash does not follow the chain (as an attacker with INSERT could).
        async with get_engine().begin() as c:
            return int(
                await c.scalar(
                    text(
                        "INSERT INTO audit_logs(ts,action,resource_type,decision,prev_hash,row_hash) "
                        "VALUES (now(),'forged','test','allow',:p,:h) RETURNING id"
                    ),
                    {"p": "0" * 64, "h": "f" * 64},
                )
            )

    forged_id = asyncio.run(forge())
    ok, first_break = asyncio.run(verify())
    asyncio.run(get_engine().dispose())
    assert not ok and first_break == forged_id
