"""Synthetic expense limits and purchase orders (spec 8, ADR-0014). Idempotent."""

import uuid
from decimal import Decimal

from sqlalchemy import select

from app.db.models import Department, User
from app.db.session import get_sessionmaker
from app.modules.accounting import procurement
from app.modules.accounting.models import ExpenseLimit, PurchaseOrder

LIMITS = {"HR": 30_000_000, "ACCOUNTING": 50_000_000, "MARKETING": 80_000_000, "IT": 50_000_000}

# po_no, vendor, tax code, lines (name, ordered, unit price), received quantities
ORDERS: list[tuple[str, str, str, list[tuple[str, int, int]], list[int]]] = [
    (
        "PO-2026-001",
        "CÔNG TY TNHH VĂN PHÒNG PHẨM MINH AN",
        "0101234567",
        [
            ("Giấy in A4 Double A 70gsm", 20, 85_000),
            ("Giấy in A4 Double A 80gsm", 10, 97_000),
            ("Mực in HP 107A đen", 4, 1_250_000),
        ],
        [20, 6, 4],
    ),
    (
        "PO-2026-002",
        "CÔNG TY TNHH THIẾT BỊ SAO VIỆT",
        "0307654321",
        [("Màn hình Dell P2422H 24 inch", 5, 4_900_000)],
        [],
    ),
]


async def seed_orders() -> int:
    """Ordered by Marketing: entered by accounting, received by Marketing staff."""
    async with get_sessionmaker()() as session:
        people = {
            u.email.split("@")[0]: u
            for u in (await session.scalars(select(User).where(User.email.like("%@deptpilot.%"))))
        }
        have = set((await session.scalars(select(PurchaseOrder.po_no))).all())
    if "giang.hm" not in people or "linh.bt" not in people:
        return 0
    created = 0
    for po_no, vendor, tax_code, lines, received in ORDERS:
        if po_no in have:
            continue
        po = await procurement.create_order(
            actor_id=people["giang.hm"].id,
            department_id=people["linh.bt"].department_id,
            po_no=po_no,
            vendor_name=vendor,
            vendor_tax_code=tax_code,
            currency="VND",
            lines=[
                procurement.NewLine(name, Decimal(q), Decimal(p), Decimal(10))
                for name, q, p in lines
            ],
        )
        if received:
            async with get_sessionmaker()() as session:
                ids = [ln.id for ln in await procurement.order_lines(session, po.id)]
            await procurement.record_receipt(
                po.id,
                people["linh.bt"].id,
                {uuid.UUID(i): Decimal(q) for i, q in zip(ids, received, strict=True)},
            )
        created += 1
    return created


async def seed_accounting() -> dict[str, int]:
    created = 0
    async with get_sessionmaker()() as session, session.begin():
        depts = {d.name: d.id for d in (await session.scalars(select(Department))).all()}
        have = set((await session.scalars(select(ExpenseLimit.department_id))).all())
        for name, amount in LIMITS.items():
            if name in depts and depts[name] not in have:
                session.add(
                    ExpenseLimit(department_id=depts[name], max_amount_per_invoice=Decimal(amount))
                )
                created += 1
    return {"expense_limits": created, "purchase_orders": await seed_orders()}
