"""Outbound notifications with a delivery record (never claims "sent" when it failed)."""

import logging
import uuid
from collections.abc import Awaitable, Callable

from sqlalchemy import update

from app.db.models import Notification, User
from app.db.session import get_sessionmaker

logger = logging.getLogger(__name__)

# (telegram_chat_id, text) -> delivered?  Replaced in tests; set by the Telegram adapter.
Sender = Callable[[int, str], Awaitable[bool]]
_sender: Sender | None = None


def set_sender(sender: Sender | None) -> None:
    global _sender
    _sender = sender


async def notify_user(user_id: uuid.UUID, text: str) -> str:
    """Send ``text`` to the user's linked Telegram DM. Returns the delivery status."""
    async with get_sessionmaker()() as session, session.begin():
        user = await session.get(User, user_id)
        note = Notification(user_id=user_id, channel="telegram", status="queued")
        session.add(note)
    if user is None or user.telegram_user_id is None:
        status = "no_channel"
    elif _sender is None:
        status = "no_sender"
    else:
        try:
            status = "sent" if await _sender(user.telegram_user_id, text) else "failed"
        except Exception as exc:  # delivery problems must not break the workflow
            logger.warning("notification failed", extra={"event": f"notify_{type(exc).__name__}"})
            status = "failed"
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(
            update(Notification).where(Notification.id == note.id).values(status=status)
        )
    return status
