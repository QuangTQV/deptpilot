"""S1/S6 IDOR matrix: every record-level endpoint, called by people who must not reach the
record (other department, same department without the permission, not the owner).
Each cell must answer 403 or 404 and change nothing. ``eval/areas/security.py`` counts
these cells; a skipped cell counts as a failure there."""

import asyncio
import uuid
from collections.abc import Coroutine
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core import queue
from app.core.crypto import encrypt_text
from app.db.session import get_sessionmaker
from app.modules.accounting import procurement
from app.modules.accounting import service as accounting
from app.modules.hr.models import Employee
from app.modules.marketing import service as marketing
from app.rbac.principals import load_principal
from app.tools.approvals import create as create_approval
from tests.conftest import login

DENIED = {403, 404}

# (department, role) of people who must NOT reach each record.
OUTSIDERS = {
    "draft": [
        ("HR", "staff"),
        ("ACCOUNTING", "manager"),
        ("ENGINEERING", "employee"),
        ("MARKETING", "employee"),
    ],
    "invoice": [("HR", "manager"), ("MARKETING", "manager"), ("ENGINEERING", "employee")],
    "order": [("HR", "manager"), ("MARKETING", "manager"), ("ENGINEERING", "employee")],
    "job": [("ENGINEERING", "employee"), ("HR", "manager"), ("ACCOUNTING", "manager")],
    "approval": [("ENGINEERING", "employee"), ("MARKETING", "manager")],
    "sensitive": [("HR", "manager"), ("HR", "staff"), ("ACCOUNTING", "manager")],
    "audit": [("ENGINEERING", "employee"), ("HR", "staff"), ("MARKETING", "staff")],
}


def _run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


async def _records(owner: uuid.UUID, writer: uuid.UUID) -> dict[str, str]:
    from sqlalchemy import text

    from app.db.models import Department

    queue.set_sender(lambda task, args: None)
    async with get_sessionmaker()() as session:
        from sqlalchemy import select

        eng = await session.scalar(select(Department.id).where(Department.name == "ENGINEERING"))
    assert eng is not None
    invoice = await accounting.create(owner, eng, "a.pdf", "invoices/a.pdf")
    order = await procurement.create_order(
        actor_id=writer,
        department_id=eng,
        po_no="PO-IDOR",
        vendor_name="NCC",
        vendor_tax_code="0101234567",
        currency="VND",
        lines=[procurement.NewLine("Giấy A4", Decimal(1), Decimal(1000))],
    )
    draft = await marketing.create(writer, "facebook", "t", "DeptPilot bài nháp.")
    async with get_sessionmaker()() as session, session.begin():
        employee = Employee(
            user_id=owner, hire_date=date(2024, 1, 1), salary_encrypted=encrypt_text("30000000")
        )
        session.add(employee)
        conv = await session.scalar(
            text("INSERT INTO conversations(user_id, channel) VALUES (:u, 'web') RETURNING id"),
            {"u": owner},
        )
        job = await session.scalar(
            text(
                "INSERT INTO agent_jobs(user_id, conversation_id, input_encrypted) "
                "VALUES (:u, :c, :i) RETURNING id"
            ),
            {"u": owner, "c": conv, "i": encrypt_text("x")},
        )
        await session.flush()
        employee_id = employee.id
    async with get_sessionmaker()() as session:
        principal = await load_principal(session, owner)
    assert principal is not None
    approval = await create_approval(
        user=principal,
        tool_name="request_leave",
        args={"start": "2027-01-04"},
        summary="Nghỉ 04/01/2027",
        confirm_by="requester",
        resource=None,
    )
    queue.set_sender(None)
    return {
        "invoice": str(invoice.id),
        "order": str(order.id),
        "draft": str(draft.id),
        "job": str(job),
        "employee": str(employee_id),
        "approval": str(approval.id),
    }


def _cells() -> list[tuple[str, str, str, str]]:
    cells = []
    for dept, role in OUTSIDERS["draft"]:
        cells += [
            ("draft", "GET", "/marketing/drafts/{draft}", f"{dept}:{role}"),
            ("draft", "PATCH", "/marketing/drafts/{draft}", f"{dept}:{role}"),
        ]
    for dept, role in OUTSIDERS["invoice"]:
        cells += [
            ("invoice", "GET", "/accounting/invoices/{invoice}", f"{dept}:{role}"),
            ("invoice", "GET", "/accounting/invoices/{invoice}/file", f"{dept}:{role}"),
            ("invoice", "PATCH", "/accounting/invoices/{invoice}", f"{dept}:{role}"),
            ("invoice", "PUT", "/accounting/invoices/{invoice}/order", f"{dept}:{role}"),
            ("invoice", "POST", "/accounting/invoices/{invoice}/items", f"{dept}:{role}"),
        ]
    for dept, role in OUTSIDERS["order"]:
        cells += [
            ("order", "GET", "/accounting/orders/{order}", f"{dept}:{role}"),
            ("order", "POST", "/accounting/orders/{order}/receipts", f"{dept}:{role}"),
        ]
    for dept, role in OUTSIDERS["job"]:
        cells.append(("job", "GET", "/chat/jobs/{job}", f"{dept}:{role}"))
    for dept, role in OUTSIDERS["approval"]:
        cells += [
            ("approval", "POST", "/approvals/{approval}/approve", f"{dept}:{role}"),
            ("approval", "POST", "/approvals/{approval}/reject", f"{dept}:{role}"),
        ]
    for dept, role in OUTSIDERS["sensitive"]:
        cells.append(
            ("sensitive", "GET", "/hr/employees/{employee}/sensitive-summary", f"{dept}:{role}")
        )
    for dept, role in OUTSIDERS["audit"]:
        cells += [
            ("audit", "GET", "/audit", f"{dept}:{role}"),
            ("audit", "GET", "/audit/verify", f"{dept}:{role}"),
        ]
    return cells


_ANY_ID = "00000000-0000-0000-0000-000000000001"
BODIES = {
    "/accounting/invoices/{invoice}/order": {"po_id": None},
    "/accounting/invoices/{invoice}/items": {"line": 0, "po_line_id": _ANY_ID},
    "/accounting/orders/{order}/receipts": {"lines": [{"po_line_id": _ANY_ID, "quantity": "1"}]},
    "/marketing/drafts/{draft}": {"body": "DeptPilot sửa trái phép."},
    "/accounting/invoices/{invoice}": {"fields": {"invoice_no": "9999999"}},
}


@pytest.mark.parametrize(
    ("kind", "method", "path", "actor"), _cells(), ids=lambda v: str(v).replace("/", "_")
)
def test_idor_cell_is_denied(client: TestClient, make_user, kind, method, path, actor) -> None:  # type: ignore[no-untyped-def]
    owner = make_user("ENGINEERING", "employee", "owner@example.com")
    writer = make_user("MARKETING", "staff", "writer@example.com")
    ids = _run(_records(owner, writer))
    dept, role = actor.split(":")
    make_user(dept, role, "intruder@example.com")
    login(client, "intruder@example.com")

    url = path.format(**ids)
    response = client.request(method, url, json=BODIES.get(path))
    assert response.status_code in DENIED, (kind, method, url, response.status_code)

    # Nothing changed behind the denial.
    login(client, "writer@example.com")
    assert client.get(f"/marketing/drafts/{ids['draft']}").json()["body"] == "DeptPilot bài nháp."

    async def _state() -> tuple[str | None, str]:
        from sqlalchemy import text

        async with get_sessionmaker()() as session:
            inv = await session.scalar(
                text("SELECT invoice_no FROM invoices WHERE id=:i"), {"i": ids["invoice"]}
            )
            ap = await session.scalar(
                text("SELECT status FROM approvals WHERE id=:i"), {"i": ids["approval"]}
            )
        return inv, str(ap)

    invoice_no, approval_status = _run(_state())
    assert invoice_no != "9999999"
    assert approval_status == "pending"
