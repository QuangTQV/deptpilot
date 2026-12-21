"""Telegram channel: DM only, link codes, unknown users, Confirm/Cancel callbacks."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.channels.telegram import LINK_HELP, TelegramAdapter, TelegramBot, link_account
from app.core.crypto import code_hash
from app.db.models import ChannelLinkCode, User
from app.db.session import get_sessionmaker


class FakeAdapter(TelegramAdapter):
    def __init__(self) -> None:
        self.sent: list[tuple[int, str]] = []
        self.calls: list[str] = []

    async def call(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(method)
        return {"ok": True}

    async def send_text(self, chat_id: int, text: str, *, buttons: Any = None) -> bool:
        self.sent.append((chat_id, text))
        return True


def _bot() -> tuple[TelegramBot, FakeAdapter, list[uuid.UUID]]:
    adapter = FakeAdapter()
    queued: list[uuid.UUID] = []
    return TelegramBot(adapter, queued.append), adapter, queued


def _dm(user_id: int, text: str, chat_type: str = "private") -> dict[str, Any]:
    return {
        "message": {
            "chat": {"id": user_id, "type": chat_type},
            "from": {"id": user_id},
            "text": text,
        }
    }


async def _code(user_id: uuid.UUID, code: str, minutes: int = 10) -> None:
    async with get_sessionmaker()() as s, s.begin():
        s.add(
            ChannelLinkCode(
                user_id=user_id,
                code_hash=code_hash(code, "link"),
                expires_at=datetime.now(UTC) + timedelta(minutes=minutes),
            )
        )


async def _telegram_id(user_id: uuid.UUID) -> int | None:
    async with get_sessionmaker()() as s:
        return await s.scalar(select(User.telegram_user_id).where(User.id == user_id))


def test_group_messages_are_ignored(make_user) -> None:
    bot, adapter, queued = _bot()
    asyncio.run(bot.handle(_dm(555, "Tôi còn mấy ngày phép?", chat_type="group")))
    assert adapter.sent == [] and queued == []


def test_unknown_user_only_gets_link_help(make_user) -> None:
    bot, adapter, queued = _bot()
    asyncio.run(bot.handle(_dm(556, "lương của tôi bao nhiêu?")))
    assert adapter.sent == [(556, LINK_HELP)] and queued == []


def test_link_code_is_single_use_and_then_messages_become_jobs(make_user) -> None:
    user = make_user("ENGINEERING", "employee")
    asyncio.run(_code(user, "AB12CD34"))
    bot, adapter, queued = _bot()

    asyncio.run(bot.handle(_dm(777, "/link ab12cd34")))
    assert adapter.sent[-1][1] == "Đã liên kết tài khoản."
    assert asyncio.run(_telegram_id(user)) == 777
    assert asyncio.run(link_account(888, "AB12CD34")) is False  # replay refused

    asyncio.run(bot.handle(_dm(777, "Tôi còn mấy ngày phép?")))
    assert len(queued) == 1


def test_expired_code_is_refused(make_user) -> None:
    user = make_user("ENGINEERING", "employee")
    asyncio.run(_code(user, "EXPIRED1", minutes=-1))
    assert asyncio.run(link_account(999, "EXPIRED1")) is False
    assert asyncio.run(_telegram_id(user)) is None


def test_callback_from_someone_else_cannot_confirm(make_user) -> None:
    owner = make_user("ENGINEERING", "employee")
    asyncio.run(_code(owner, "OWNER123"))
    assert asyncio.run(link_account(1001, "OWNER123"))
    bot, adapter, _ = _bot()
    # A random approval id from an unlinked Telegram user: answered, nothing executed.
    query = {
        "id": "q1",
        "from": {"id": 4242},
        "data": f"ap:{uuid.uuid4()}:y",
        "message": {"chat": {"id": 4242}},
    }
    asyncio.run(bot.handle({"callback_query": query}))
    assert adapter.calls == ["answerCallbackQuery"] and adapter.sent == []


class FileAdapter(FakeAdapter):
    def __init__(self, data: bytes | None) -> None:
        super().__init__()
        self.data = data
        self.buttons: list[Any] = []

    async def download(self, file_id: str, max_bytes: int) -> bytes | None:
        return self.data

    async def send_text(self, chat_id: int, text: str, *, buttons: Any = None) -> bool:
        self.buttons.append(buttons)
        return await super().send_text(chat_id, text)


def test_an_invoice_file_needs_the_senders_confirmation(make_user) -> None:
    from app.core import queue
    from app.modules import register_all

    register_all()
    sent: list[Any] = []
    queue.set_sender(lambda task, args: sent.append(task))
    try:
        user = make_user("ENGINEERING", "employee")
        asyncio.run(_code(user, "FILE1234"))
        assert asyncio.run(link_account(2002, "FILE1234"))
        adapter = FileAdapter(b"%PDF-1.4 synthetic")
        bot = TelegramBot(adapter, lambda job_id: None)
        message = {
            "message": {
                "chat": {"id": 2002, "type": "private"},
                "from": {"id": 2002},
                "document": {"file_id": "f1", "file_name": "hoadon.pdf"},
            }
        }
        asyncio.run(bot.handle(message))
        assert adapter.sent[-1][1].startswith("Vui lòng xác nhận")
        assert adapter.buttons[-1] and adapter.buttons[-1][0].data.startswith("ap:")
        assert sent == []  # nothing is processed before the sender confirms

        bad = FileAdapter(b"MZ")
        message["message"]["document"] = {"file_id": "f2", "file_name": "virus.exe"}
        asyncio.run(TelegramBot(bad, lambda job_id: None).handle(message))
        assert "PDF" in bad.sent[-1][1]
    finally:
        queue.set_sender(None)


def test_telegram_job_results_go_back_to_the_requesters_dm(make_user) -> None:
    from app.agent import jobs
    from app.core import notify

    user = make_user("ENGINEERING", "employee")
    asyncio.run(_code(user, "JOBS1234"))
    assert asyncio.run(link_account(3003, "JOBS1234"))
    delivered: list[tuple[int, str, Any]] = []

    async def sender(chat_id: int, text: str, buttons: Any) -> bool:
        delivered.append((chat_id, text, buttons))
        return True

    notify.set_sender(sender)
    try:

        async def go() -> None:
            from app.db.models import Conversation

            async with get_sessionmaker()() as s, s.begin():
                conv = Conversation(user_id=user, channel="telegram")
                s.add(conv)
            await jobs._deliver(conv.id, user, "Xin chào", ["11111111-1111-1111-1111-111111111111"])

        asyncio.run(go())
    finally:
        notify.set_sender(None)
    assert delivered[0][0] == 3003 and delivered[0][1] == "Xin chào"
    assert delivered[0][2][0][1].startswith("ap:11111111")
