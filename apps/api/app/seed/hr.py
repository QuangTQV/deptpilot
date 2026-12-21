"""Synthetic HR data: employee records (salary encrypted), leave balances, policy documents.

Two policy documents deliberately disagree on annual leave so the conflict review shows up
in the demo (spec 8). Idempotent.
"""

import random
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.core.crypto import encrypt_text
from app.db.models import User
from app.db.session import get_sessionmaker
from app.modules.hr import service
from app.modules.hr.models import Employee, LeaveBalance
from app.rag import service as rag
from app.rag.chunking import parse
from app.rag.models import Document

POLICIES: list[tuple[str, str, str, str]] = [
    (
        "handbook-2026.md",
        "Sổ tay nhân viên 2026",
        "leave",
        """---
facts:
  annual_leave_days: 12
---
# Sổ tay nhân viên 2026

## Phép năm

Nhân viên chính thức có 12 ngày phép năm mỗi năm. Phép năm chưa dùng được chuyển sang
quý 1 năm sau.

## Nghỉ ốm

Nghỉ ốm hưởng nguyên lương tối đa 5 ngày mỗi năm, cần giấy xác nhận của cơ sở y tế.

## Thủ tục xin nghỉ

Đơn nghỉ phép năm gửi trước ít nhất 3 ngày qua DeptPilot; phòng nhân sự phê duyệt.
""",
    ),
    (
        "notice-annual-leave.md",
        "Thông báo điều chỉnh phép năm",
        "leave",
        """---
facts:
  annual_leave_days: 14
---
# Thông báo điều chỉnh phép năm

## Phép năm

Từ năm 2026, nhân viên chính thức có 14 ngày phép năm mỗi năm.
""",
    ),
    (
        "working-hours.md",
        "Nội quy giờ làm việc",
        "time",
        """# Nội quy giờ làm việc

## Giờ làm

Giờ làm việc từ 8 giờ 30 đến 17 giờ 30, thứ Hai đến thứ Sáu.

## Làm từ xa

Mỗi tuần được làm từ xa tối đa 2 ngày nếu quản lý đồng ý trước.
""",
    ),
    (
        "travel.md",
        "Quy định công tác",
        "travel",
        """# Quy định công tác

## Công tác phí

Công tác phí trong nước là 300.000 đồng mỗi ngày.

## Khách sạn

Tiền phòng khách sạn thanh toán tối đa 900.000 đồng mỗi đêm theo hóa đơn.
""",
    ),
]


async def seed_hr() -> dict[str, int]:
    rng = random.Random(2026)  # noqa: S311 - synthetic demo data, not security
    created = {"employees": 0, "documents": 0}
    async with get_sessionmaker()() as session, session.begin():
        users = (await session.scalars(select(User).order_by(User.email))).all()
        have = set((await session.scalars(select(Employee.user_id))).all())
        for user in users:
            if user.id in have:
                continue
            salary = rng.randrange(12_000_000, 45_000_000, 500_000)
            account = "".join(str(rng.randint(0, 9)) for _ in range(12))
            employee = Employee(
                user_id=user.id,
                hire_date=date(2022 + rng.randint(0, 3), rng.randint(1, 12), 1),
                salary_encrypted=encrypt_text(str(salary)),
                bank_account_encrypted=encrypt_text(account),
            )
            session.add(employee)
            await session.flush()
            for year in (2026, 2027):
                session.add(
                    LeaveBalance(
                        employee_id=employee.id,
                        year=year,
                        type="annual",
                        entitled_days=Decimal(12),
                        used_days=Decimal(0),
                    )
                )
            created["employees"] += 1
        dept = await service.hr_department_id(session)
        existing_keys = set(
            (
                await session.scalars(
                    select(Document.source_key).where(Document.department_id == dept)
                )
            ).all()
        )
    for key, title, topic, body in POLICIES:
        if key in existing_keys:
            continue
        document = await rag.ingest(
            department_id=dept,
            title=title,
            topic=topic,
            source_key=key,
            parsed=parse(key, body.encode()),
        )
        await rag.activate(document.id)
        created["documents"] += 1
    return created
