"""Provider-agnostic LLM gateway (spec 4.7).

Business code calls ``get_gateway().chat(task, request)``; ``config/llm.yaml`` decides which
provider chain serves a task. This module never imports a vendor SDK.
"""

import asyncio
import json
import logging
import os
import random
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Protocol, TypeVar

import yaml
from pydantic import BaseModel, ValidationError

from app.llm.providers.fake import FakeProvider
from app.llm.providers.openai_compat import OpenAICompatProvider
from app.llm.types import (
    Block,
    ChatRequest,
    ChatResponse,
    GatewayError,
    Message,
    ProviderUnavailable,
    RateLimitError,
    StructuredOutputFailed,
)
from app.observability import metrics

logger = logging.getLogger(__name__)
CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"

Sensitivity = Literal["normal", "sensitive"]
M = TypeVar("M", bound=BaseModel)


class SensitiveDataRoutingError(GatewayError):
    """Sensitive data would have gone to a provider that is not local (S7)."""


class Provider(Protocol):
    model: str

    async def chat(self, req: ChatRequest) -> ChatResponse: ...


@dataclass
class ProviderEntry:
    name: str
    provider: Any
    local: bool
    model: str
    failures: int = 0
    open_until: float = 0.0


@dataclass
class GatewayConfig:
    tasks: dict[str, list[str]]
    attempts: int = 3
    base_delay_s: float = 0.5
    max_delay_s: float = 4.0
    failure_threshold: int = 3
    open_seconds: float = 30.0
    prices: dict[str, dict[str, float]] = field(default_factory=dict)


def _build_provider(spec: dict[str, Any]) -> tuple[Any, str]:
    kind = spec["type"]
    if kind == "fake":
        return FakeProvider(), "fake"
    if kind == "openai_compat":
        model = os.environ.get(spec.get("model_env", ""), "") or spec["model"]
        base_url = os.environ.get(spec.get("base_url_env", ""), "")
        if not base_url:
            return None, model
        api_key = os.environ.get(spec.get("api_key_env", ""), "") or None
        extra_raw = os.environ.get(spec.get("extra_body_env", ""), "")
        extra = json.loads(extra_raw) if extra_raw else spec.get("extra_body")
        if extra is not None and not isinstance(extra, dict):
            raise ValueError(f"{spec.get('extra_body_env')} must be a JSON object")
        provider = OpenAICompatProvider(
            base_url=base_url, model=model, api_key=api_key, extra_body=extra
        )
        return provider, model
    raise ValueError(f"unknown provider type {kind!r}")


class LLMGateway:
    def __init__(self, providers: dict[str, ProviderEntry], config: GatewayConfig) -> None:
        self.providers = providers
        self.config = config

    @classmethod
    def from_files(cls) -> "LLMGateway":
        raw = yaml.safe_load((CONFIG_DIR / "llm.yaml").read_text())
        prices = yaml.safe_load((CONFIG_DIR / "prices.yaml").read_text()).get("models", {})
        providers: dict[str, ProviderEntry] = {}
        for name, spec in raw["providers"].items():
            provider, model = _build_provider(spec)
            if provider is not None:
                providers[name] = ProviderEntry(name, provider, bool(spec.get("local")), model)
        override = [p.strip() for p in os.environ.get("LLM_PROVIDER_CHAIN", "").split(",") if p]
        tasks = {task: override or chain for task, chain in raw["tasks"].items()}
        retry, breaker = raw.get("retry", {}), raw.get("circuit_breaker", {})
        config = GatewayConfig(
            tasks=tasks,
            attempts=int(retry.get("attempts", 3)),
            base_delay_s=float(retry.get("base_delay_s", 0.5)),
            max_delay_s=float(retry.get("max_delay_s", 4.0)),
            failure_threshold=int(breaker.get("failure_threshold", 3)),
            open_seconds=float(breaker.get("open_seconds", 30)),
            prices=prices,
        )
        return cls(providers, config)

    def chain(self, task: str, sensitivity: Sensitivity) -> list[ProviderEntry]:
        names = self.config.tasks.get(task) or self.config.tasks.get("chat_default", [])
        entries = [self.providers[n] for n in names if n in self.providers]
        if sensitivity == "sensitive":
            local = [e for e in entries if e.local]
            if not local:
                raise SensitiveDataRoutingError(
                    f"task {task!r} carries sensitive data but has no local provider"
                )
            return local
        return entries

    async def chat(
        self, task: str, req: ChatRequest, *, sensitivity: Sensitivity = "normal"
    ) -> ChatResponse:
        entries = self.chain(task, sensitivity)
        if not entries:
            raise ProviderUnavailable(f"no provider configured for task {task!r}")
        last_error: Exception | None = None
        for entry in entries:
            if entry.open_until > time.monotonic():
                continue  # circuit open
            for attempt in range(self.config.attempts):
                started = time.perf_counter()
                try:
                    if isinstance(entry.provider, FakeProvider):
                        response = await entry.provider.chat(req, task)
                    else:
                        response = await entry.provider.chat(req)
                except (RateLimitError, ProviderUnavailable) as exc:
                    last_error = exc
                    self._observe(entry, task, "error", time.perf_counter() - started, None)
                    if attempt + 1 < self.config.attempts:
                        await asyncio.sleep(self._backoff(attempt))
                    continue
                self._observe(entry, task, "ok", time.perf_counter() - started, response)
                entry.failures = 0
                return response
            entry.failures += 1
            if entry.failures >= self.config.failure_threshold:
                entry.open_until = time.monotonic() + self.config.open_seconds
                logger.warning("circuit opened", extra={"event": "llm_circuit_open"})
        raise ProviderUnavailable("every provider for this task failed") from last_error

    async def structured(
        self,
        task: str,
        req: ChatRequest,
        schema: type[M],
        *,
        sensitivity: Sensitivity = "normal",
    ) -> M:
        """Ask for JSON matching ``schema``; on a validation error retry once with the error."""
        req.response_schema = schema.model_json_schema()
        response = await self.chat(task, req, sensitivity=sensitivity)
        try:
            return schema.model_validate_json(_text(response))
        except ValidationError as exc:
            retry = ChatRequest(
                messages=[
                    *req.messages,
                    Message("assistant", [Block(type="text", text=_text(response))]),
                    Message(
                        "user",
                        [
                            Block(
                                type="text",
                                text="The JSON did not match the schema: "
                                + "; ".join(e["msg"] for e in exc.errors()[:5])
                                + ". Reply with corrected JSON only.",
                            )
                        ],
                    ),
                ],
                response_schema=req.response_schema,
                temperature=req.temperature,
                max_tokens=req.max_tokens,
                timeout_s=req.timeout_s,
            )
            second = await self.chat(task, retry, sensitivity=sensitivity)
            try:
                return schema.model_validate_json(_text(second))
            except ValidationError as final:
                raise StructuredOutputFailed("model output did not match the schema") from final

    def _backoff(self, attempt: int) -> float:
        delay = min(self.config.max_delay_s, self.config.base_delay_s * 2**attempt)
        return delay * random.uniform(0.5, 1.0)  # noqa: S311 - jitter, not security

    def _observe(
        self,
        entry: ProviderEntry,
        task: str,
        status: str,
        seconds: float,
        response: ChatResponse | None,
    ) -> None:
        model = response.model if response else entry.model
        metrics.llm_requests_total.labels(entry.name, model, task, status).inc()
        metrics.llm_latency_seconds.labels(task).observe(seconds)
        if response is None:
            return
        usage = response.usage
        metrics.llm_tokens_total.labels("input", model).inc(usage.input_tokens)
        metrics.llm_tokens_total.labels("output", model).inc(usage.output_tokens)
        price = self.config.prices.get(model, {})
        cost = (
            usage.input_tokens * price.get("input", 0.0)
            + usage.output_tokens * price.get("output", 0.0)
        ) / 1_000_000
        # Always touch the series, so a free or unpriced model shows $0 instead of "No data".
        metrics.llm_cost_usd_total.labels(model).inc(cost)


def _text(response: ChatResponse) -> str:
    return "".join(b.text or "" for b in response.content if b.type == "text").strip()


@lru_cache
def get_gateway() -> LLMGateway:
    return LLMGateway.from_files()


def fake_provider() -> FakeProvider:
    """The gateway's fake provider (tests and demos script it)."""
    entry = get_gateway().providers["fake"]
    assert isinstance(entry.provider, FakeProvider)
    return entry.provider
