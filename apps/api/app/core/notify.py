"""Outbound notifications with a delivery record (never claims "sent" when it failed).

Any process can notify: when no sender was installed (tests install one), the Telegram Bot
API is called directly with the configured token, with a small bounded retry.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable

import httpx
from sqlalchemy import update

from app.core.config import get_settings
from app.db.models import Notification, User
from app.db.session import get_sessionmaker

logger = logging.getLogger(__name__)

Buttons = list[tuple[str, str]]  # (label, callback data)
# (telegram_chat_id, text, buttons) -> delivered?
Sender = Callable[[int, str, Buttons | None], Awaitable[bool]]
_sender: Sender | None = None
ATTEMPTS = 3


def set_sender(sender: Sender | None) -> None:
    global _sender
    _sender = sender


async def telegram_send(chat_id: int, text: str, buttons: Buttons | None = None) -> bool:
    token = get_settings().telegram_bot_token
    if not token:
        return False
    payload: dict[str, object] = {"chat_id": chat_id, "text": text[:4000]}
    if buttons:
        payload["reply_markup"] = {
            "inline_keyboard": [[{"text": label, "callback_data": data} for label, data in buttons]]
        }
    async with httpx.AsyncClient(timeout=15) as client:
        for attempt in range(ATTEMPTS):
            try:
                response = await client.post(
                    f"https://api.telegram.org/bot{token}/sendMessage", json=payload
                )
                if response.status_code == 200 and response.json().get("ok"):
                    return True
                if response.status_code < 500 and response.status_code != 429:
                    return False  # a client error will not get better by retrying
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.5 * 2**attempt)
    return False


def _active_sender() -> Sender | None:
    if _sender is not None:
        return _sender
    return telegram_send if get_settings().telegram_bot_token else None


async def notify_user(user_id: uuid.UUID, text: str, buttons: Buttons | None = None) -> str:
    """Send ``text`` to the user's linked Telegram DM. Returns the delivery status."""
    async with get_sessionmaker()() as session, session.begin():
        user = await session.get(User, user_id)
        note = Notification(user_id=user_id, channel="telegram", status="queued")
        session.add(note)
    sender = _active_sender()
    if user is None or user.telegram_user_id is None:
        status = "no_channel"
    elif sender is None:
        status = "no_sender"
    else:
        try:
            delivered = await sender(user.telegram_user_id, text, buttons)
            status = "sent" if delivered else "failed"
        except Exception as exc:  # delivery problems must not break the workflow
            logger.warning("notification failed", extra={"event": f"notify_{type(exc).__name__}"})
            status = "failed"
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(
            update(Notification).where(Notification.id == note.id).values(status=status)
        )
    return status
