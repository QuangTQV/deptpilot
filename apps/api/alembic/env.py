"""Alembic environment: async engine, URL from settings (never from alembic.ini)."""

import asyncio

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings
from app.db import models as _core_models  # noqa: F401  (register tables)
from app.db.base import Base
from app.modules.accounting import models as _accounting_models  # noqa: F401
from app.modules.hr import models as _hr_models  # noqa: F401
from app.modules.marketing import models as _marketing_models  # noqa: F401
from app.rag import models as _rag_models  # noqa: F401

target_metadata = Base.metadata


def run_offline() -> None:
    context.configure(
        url=get_settings().database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def _run(connection) -> None:  # type: ignore[no-untyped-def]
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_online() -> None:
    engine = create_async_engine(get_settings().database_url)
    async with engine.connect() as connection:
        await connection.run_sync(_run)
    await engine.dispose()


if context.is_offline_mode():
    run_offline()
else:
    asyncio.run(run_online())
