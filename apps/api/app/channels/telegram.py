"""Telegram channel (spec 4.8) over the Bot HTTP API with httpx (no SDK).

Private chats only: anything from a group is ignored, so personal data never lands in a
group. Unknown Telegram users only get the "link your account" message.
Run the poller with ``python -m app.channels.telegram``.
"""

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select, update

from app.core import audit
from app.core.config import get_settings
from app.core.crypto import code_hash
from app.db.models import ChannelLinkCode, User
from app.db.session import get_sessionmaker
from app.rbac.policy import Principal
from app.rbac.principals import load_principal

logger = logging.getLogger(__name__)

LINK_HELP = (
    "Tài khoản Telegram này chưa được liên kết. Đăng nhập dashboard DeptPilot, tạo mã "
    "liên kết rồi gửi: /link MÃ"
)
HELP = (
    'Nhắn yêu cầu như nhắn với đồng nghiệp, ví dụ: "Tôi còn mấy ngày phép?", '
    '"Cho tôi nghỉ phép 25/12 vì việc gia đình". Việc có tác dụng phụ luôn cần bạn bấm '
    "Xác nhận."
)


@dataclass(frozen=True)
class Button:
    text: str
    data: str


class TelegramAdapter:
    def __init__(self, token: str, client: httpx.AsyncClient | None = None) -> None:
        self._base = f"https://api.telegram.org/bot{token}"
        self._client = client or httpx.AsyncClient(timeout=40)

    async def call(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        response = await self._client.post(f"{self._base}/{method}", json=payload)
        data: dict[str, Any] = response.json()
        if not data.get("ok"):
            raise RuntimeError(f"telegram {method} failed")
        return data

    async def send_text(
        self, chat_id: int, text: str, *, buttons: list[Button] | None = None
    ) -> bool:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text[:4000]}
        if buttons:
            payload["reply_markup"] = {
                "inline_keyboard": [[{"text": b.text, "callback_data": b.data} for b in buttons]]
            }
        try:
            await self.call("sendMessage", payload)
            return True
        except (httpx.HTTPError, RuntimeError):
            return False

    async def send_plain(self, chat_id: int, text: str) -> bool:
        return await self.send_text(chat_id, text)


def approval_buttons(approval_id: str) -> list[Button]:
    return [Button("✅ Xác nhận", f"ap:{approval_id}:y"), Button("✖️ Hủy", f"ap:{approval_id}:n")]


async def _user_by_telegram(telegram_id: int) -> Principal | None:
    async with get_sessionmaker()() as session:
        user_id = await session.scalar(select(User.id).where(User.telegram_user_id == telegram_id))
        return await load_principal(session, user_id) if user_id else None


async def link_account(telegram_id: int, code: str) -> bool:
    now = datetime.now(UTC)
    digest = code_hash(code.strip().upper(), "link")
    async with get_sessionmaker()() as session, session.begin():
        row = await session.scalar(
            update(ChannelLinkCode)
            .where(
                ChannelLinkCode.code_hash == digest,
                ChannelLinkCode.used_at.is_(None),
                ChannelLinkCode.expires_at > now,
            )
            .values(used_at=now)
            .returning(ChannelLinkCode.user_id)
        )
        if row is None:
            ok, user_id = False, None
        else:
            # One Telegram account per user and vice versa.
            await session.execute(
                update(User)
                .where(User.telegram_user_id == telegram_id)
                .values(telegram_user_id=None)
            )
            await session.execute(
                update(User).where(User.id == row).values(telegram_user_id=telegram_id)
            )
            ok, user_id = True, row
    await audit.record(
        "channel.link",
        actor_id=user_id,
        resource_type="user",
        resource_id=str(user_id) if user_id else None,
        decision="allow" if ok else "deny",
        details={"channel": "telegram"},
    )
    return ok


class TelegramBot:
    def __init__(self, adapter: TelegramAdapter, enqueue: Any) -> None:
        self.adapter = adapter
        self.enqueue = enqueue

    async def handle(self, update_: dict[str, Any]) -> None:
        if "callback_query" in update_:
            await self._callback(update_["callback_query"])
            return
        message = update_.get("message") or {}
        chat = message.get("chat") or {}
        if chat.get("type") != "private":
            return  # never answer in groups (personal data must stay in DMs)
        telegram_id = int((message.get("from") or {}).get("id", 0))
        text = (message.get("text") or "").strip()
        if not telegram_id or not text:
            return
        if text.startswith("/link"):
            parts = text.split(maxsplit=1)
            ok = len(parts) == 2 and await link_account(telegram_id, parts[1])
            await self.adapter.send_text(
                chat["id"], "Đã liên kết tài khoản." if ok else "Mã không hợp lệ hoặc đã hết hạn."
            )
            return
        user = await _user_by_telegram(telegram_id)
        if user is None:
            await self.adapter.send_text(chat["id"], LINK_HELP)
            return
        if text in ("/start", "/help"):
            await self.adapter.send_text(chat["id"], HELP)
            return
        from app.agent.jobs import create_job

        job = await create_job(
            user, text[:4000], channel="telegram", conversation_id=None, request_id=uuid.uuid4().hex
        )
        self.enqueue(job.id)

    async def _callback(self, query: dict[str, Any]) -> None:
        data = str(query.get("data") or "")
        telegram_id = int((query.get("from") or {}).get("id", 0))
        chat_id = ((query.get("message") or {}).get("chat") or {}).get("id")
        await self.adapter.call("answerCallbackQuery", {"callback_query_id": query.get("id")})
        parts = data.split(":")
        user = await _user_by_telegram(telegram_id)
        if len(parts) != 3 or parts[0] != "ap" or user is None or chat_id is None:
            return
        try:
            approval_id = uuid.UUID(parts[1])
        except ValueError:
            return
        from app.tools import approvals
        from app.tools.registry import registry

        outcome = await approvals.decide(
            approval_id, user, approve=parts[2] == "y", registry=registry
        )
        messages = {
            "executed": f"✅ {outcome.message}",
            "rejected": "Đã hủy yêu cầu.",
            "expired": "Yêu cầu xác nhận đã hết hạn.",
            "conflict": "Yêu cầu này đã được xử lý.",
            "failed": "Không thực hiện được yêu cầu.",
        }
        await self.adapter.send_text(
            chat_id, messages.get(outcome.status, "Không tìm thấy yêu cầu.")
        )


async def poll(bot: TelegramBot) -> None:  # pragma: no cover - network loop
    offset = 0
    while True:
        try:
            data = await bot.adapter.call("getUpdates", {"offset": offset, "timeout": 30})
        except (httpx.HTTPError, RuntimeError):
            await asyncio.sleep(5)
            continue
        for item in data.get("result", []):
            offset = max(offset, int(item["update_id"]) + 1)
            try:
                await bot.handle(item)
            except Exception as exc:
                logger.error(
                    "telegram update failed",
                    exc_info=exc,
                    extra={"event": "telegram_update_failed"},
                )


def main() -> None:  # pragma: no cover
    from app.core.logging import configure_logging
    from app.core.notify import set_sender
    from app.modules import register_all
    from app.workers.celery_app import enqueue_agent_job

    settings = get_settings()
    configure_logging(settings.log_level)
    if not settings.telegram_bot_token:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set")
    register_all()
    adapter = TelegramAdapter(settings.telegram_bot_token)
    set_sender(adapter.send_plain)
    asyncio.run(poll(TelegramBot(adapter, enqueue_agent_job)))


if __name__ == "__main__":  # pragma: no cover
    main()
