"""Regression: a worker process runs many tasks, each in its own event loop."""

import pytest

from app.workers import celery_app


class _Engine:
    def __init__(self) -> None:
        self.disposed = 0

    async def dispose(self) -> None:
        self.disposed += 1


def test_each_task_disposes_the_db_pool_even_when_it_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = _Engine()
    monkeypatch.setattr("app.db.session.get_engine", lambda: engine)

    async def ok() -> None:
        return None

    async def boom() -> None:
        raise RuntimeError("task failed")

    celery_app.run_async(ok)
    with pytest.raises(RuntimeError):
        celery_app.run_async(boom)
    celery_app.run_async(ok)
    assert engine.disposed == 3
