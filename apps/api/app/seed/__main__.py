"""Synthetic demo data: ``python -m app.seed``. Idempotent. Password from SEED_PASSWORD."""

import asyncio
import os
import sys

from sqlalchemy import select

from app.auth.passwords import hash_password
from app.db.models import Department, Role, User
from app.db.session import get_sessionmaker
from app.seed import modules

USERS = [
    ("admin@deptpilot.example.com", "Quản trị", "IT", Role.admin),
    ("an.nv@deptpilot.example.com", "Nguyễn Văn An", "HR", Role.employee),
    ("binh.tt@deptpilot.example.com", "Trần Thị Bình", "HR", Role.staff),
    ("cuong.lv@deptpilot.example.com", "Lê Văn Cường", "HR", Role.manager),
    ("dung.pt@deptpilot.example.com", "Phạm Thu Dung", "ACCOUNTING", Role.employee),
    ("giang.hm@deptpilot.example.com", "Hoàng Minh Giang", "ACCOUNTING", Role.staff),
    ("hai.dq@deptpilot.example.com", "Đỗ Quang Hải", "ACCOUNTING", Role.manager),
    ("khanh.vt@deptpilot.example.com", "Vũ Thị Khánh", "MARKETING", Role.employee),
    ("linh.bt@deptpilot.example.com", "Bùi Thảo Linh", "MARKETING", Role.staff),
    ("minh.nd@deptpilot.example.com", "Ngô Đức Minh", "MARKETING", Role.manager),
    ("nam.ta@deptpilot.example.com", "Tạ Anh Nam", "IT", Role.employee),
]


async def seed_users(password: str) -> int:
    created = 0
    password_hash = hash_password(password)
    async with get_sessionmaker()() as session, session.begin():
        depts = {d.name: d.id for d in (await session.scalars(select(Department))).all()}
        existing = set((await session.scalars(select(User.email))).all())
        for email, name, dept, role in USERS:
            if email in existing:
                continue
            session.add(
                User(
                    email=email,
                    name=name,
                    password_hash=password_hash,
                    department_id=depts[dept],
                    role=role,
                )
            )
            created += 1
    return created


async def main() -> int:
    password = os.environ.get("SEED_PASSWORD", "")
    if len(password) < 12:
        print("Set SEED_PASSWORD (12+ characters) for the demo accounts.", file=sys.stderr)
        return 2
    created = await seed_users(password)
    print(f"seed: {created} user(s) created")
    await modules.seed_all()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
