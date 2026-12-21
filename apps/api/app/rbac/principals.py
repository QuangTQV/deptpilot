import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Department, User
from app.rbac.policy import Principal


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
