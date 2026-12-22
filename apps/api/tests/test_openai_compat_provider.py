"""OpenAI-compatible provider: request body and how odd upstream replies are treated."""

import json
from typing import Any

import httpx
import pytest

from app.llm.providers.openai_compat import OpenAICompatProvider
from app.llm.types import Block, ChatRequest, Message, ProviderUnavailable


def _install(
    monkeypatch: pytest.MonkeyPatch, reply: dict[str, Any], seen: list[dict[str, Any]]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=reply)

    real = httpx.AsyncClient

    def client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client)


def _request() -> ChatRequest:
    return ChatRequest(messages=[Message("user", [Block(type="text", text="xin chào")])])


def _reply(content: str | None, finish: str) -> dict[str, Any]:
    return {
        "choices": [{"message": {"content": content}, "finish_reason": finish}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 7},
    }


async def test_extra_body_is_sent_but_cannot_override_core_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict[str, Any]] = []
    _install(monkeypatch, _reply("chào", "stop"), seen)
    provider = OpenAICompatProvider(
        base_url="http://llm.test/v1",
        model="m",
        extra_body={"reasoning": {"enabled": False}, "model": "other", "messages": []},
    )
    response = await provider.chat(_request())
    assert response.content[0].text == "chào"
    assert seen[0]["reasoning"] == {"enabled": False}
    assert seen[0]["model"] == "m"
    assert seen[0]["messages"][0]["role"] == "user"


@pytest.mark.parametrize("finish", ["length", "error"])
async def test_empty_completion_cut_off_is_a_provider_failure(
    monkeypatch: pytest.MonkeyPatch, finish: str
) -> None:
    """Seen on OpenRouter: hidden reasoning used the budget and no answer came back."""
    _install(monkeypatch, _reply(None, finish), [])
    provider = OpenAICompatProvider(base_url="http://llm.test/v1", model="m")
    with pytest.raises(ProviderUnavailable):
        await provider.chat(_request())


async def test_empty_completion_with_stop_is_returned_as_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch, _reply("", "stop"), [])
    provider = OpenAICompatProvider(base_url="http://llm.test/v1", model="m")
    response = await provider.chat(_request())
    assert response.content == []
