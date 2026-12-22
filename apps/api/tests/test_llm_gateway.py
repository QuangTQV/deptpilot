"""Gateway resilience and structured output (spec 4.7)."""

import asyncio

import pytest
from pydantic import BaseModel

from app.llm.gateway import GatewayConfig, LLMGateway, ProviderEntry
from app.llm.providers.fake import FakeProvider, text_reply
from app.llm.types import (
    Block,
    ChatRequest,
    ChatResponse,
    Message,
    ProviderUnavailable,
    RateLimitError,
    StructuredOutputFailed,
)


class Flaky(FakeProvider):
    def __init__(self, failures: int, exc: type[Exception] = RateLimitError) -> None:
        super().__init__()
        self.failures = failures
        self.exc = exc
        self.calls = 0

    async def chat(self, req: ChatRequest, task: str = "chat_default") -> ChatResponse:
        self.calls += 1
        if self.calls <= self.failures:
            raise self.exc("boom")
        return await super().chat(req, task)


def _req() -> ChatRequest:
    return ChatRequest(messages=[Message("user", [Block(type="text", text="hi")])])


def _cfg(chain: list[str]) -> GatewayConfig:
    return GatewayConfig(
        tasks={"chat_default": chain},
        attempts=3,
        base_delay_s=0.0,
        max_delay_s=0.0,
        failure_threshold=1,
        open_seconds=60,
    )


def test_retries_then_succeeds() -> None:
    flaky = Flaky(2)
    gw = LLMGateway({"a": ProviderEntry("a", flaky, True, "fake")}, _cfg(["a"]))
    asyncio.run(gw.chat("chat_default", _req()))
    assert flaky.calls == 3


def test_falls_back_and_opens_the_circuit() -> None:
    dead, backup = Flaky(99, ProviderUnavailable), FakeProvider()
    gw = LLMGateway(
        {"a": ProviderEntry("a", dead, True, "x"), "b": ProviderEntry("b", backup, True, "y")},
        _cfg(["a", "b"]),
    )
    asyncio.run(gw.chat("chat_default", _req()))
    asyncio.run(gw.chat("chat_default", _req()))
    assert dead.calls == 3  # second call skipped the open circuit
    assert len(backup.requests) == 2


def test_all_providers_failing_raises() -> None:
    gw = LLMGateway({"a": ProviderEntry("a", Flaky(99), True, "x")}, _cfg(["a"]))
    with pytest.raises(ProviderUnavailable):
        asyncio.run(gw.chat("chat_default", _req()))


class Out(BaseModel):
    total: int


def test_structured_output_retries_once_with_the_error() -> None:
    fake = FakeProvider([text_reply('{"total": "many"}'), text_reply('{"total": 7}')])
    gw = LLMGateway({"a": ProviderEntry("a", fake, True, "fake")}, _cfg(["a"]))
    assert asyncio.run(gw.structured("chat_default", _req(), Out)).total == 7
    retry_prompt = fake.requests[1][1].messages[-1].content[0].text or ""
    assert "did not match" in retry_prompt


def test_structured_output_gives_up_after_one_retry() -> None:
    fake = FakeProvider([text_reply("nope"), text_reply("still nope")])
    gw = LLMGateway({"a": ProviderEntry("a", fake, True, "fake")}, _cfg(["a"]))
    with pytest.raises(StructuredOutputFailed):
        asyncio.run(gw.structured("chat_default", _req(), Out))


def test_metrics_endpoint_has_low_cardinality_route_labels(client, monkeypatch) -> None:
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "metrics_token", "scrape-secret")
    client.get("/health")
    client.get("/no/such/thing/123")
    denied = client.get("/metrics")
    assert denied.status_code == 401 and denied.json()["error"]["request_id"]
    assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
    body = client.get("/metrics", headers={"Authorization": "Bearer scrape-secret"}).text
    assert 'http_requests_total{method="GET",route="/health",status="200"}' in body
    assert "/no/such/thing/123" not in body


def test_status_gauge_drops_vanished_status_to_zero() -> None:
    """A status with no rows left reads 0, not its last count (dashboard showed a stale 1)."""
    from prometheus_client import Gauge

    from app.observability import db_gauges

    gauge = Gauge("test_status_gauge", "test", ["status"])
    db_gauges._seen["test"] = set()
    db_gauges._set_statuses(gauge, "test", [("processing", 1), ("validated", 3)])
    db_gauges._set_statuses(gauge, "test", [("validated", 4)])
    assert gauge.labels("processing")._value.get() == 0
    assert gauge.labels("validated")._value.get() == 4
