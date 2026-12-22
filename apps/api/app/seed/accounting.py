"""Synthetic expense limits per department (spec 8). Idempotent."""

from decimal import Decimal

from sqlalchemy import select

from app.db.models import Department
from app.db.session import get_sessionmaker
from app.modules.accounting.models import ExpenseLimit

LIMITS = {"HR": 30_000_000, "ACCOUNTING": 50_000_000, "MARKETING": 80_000_000, "IT": 50_000_000}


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
    return {"expense_limits": created}
