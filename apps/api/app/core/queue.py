"""Send background tasks by name, so modules never import the worker package."""

from collections.abc import Callable
from functools import lru_cache
from typing import Any

from app.core.config import get_settings

Sender = Callable[[str, list[Any]], None]
_override: Sender | None = None


@lru_cache
def _client() -> Any:
    from celery import Celery

    return Celery("deptpilot-client", broker=get_settings().redis_url)


def send(task: str, args: list[Any], queue: str = "agent") -> None:
    if _override is not None:
        _override(task, args)
        return
    _client().send_task(task, args=args, queue=queue)


def set_sender(sender: Sender | None) -> None:
    """Tests replace the broker with a recorder."""
    global _override
    _override = sender
