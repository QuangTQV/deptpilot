"""LLM usage read from the gateway's own Prometheus counters, so eval cost matches the metrics."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Usage:
    calls_ok: float = 0.0
    calls_failed: float = 0.0
    tokens_in: float = 0.0
    tokens_out: float = 0.0
    cost_usd: float = 0.0

    def __sub__(self, other: Usage) -> Usage:
        return Usage(
            self.calls_ok - other.calls_ok,
            self.calls_failed - other.calls_failed,
            self.tokens_in - other.tokens_in,
            self.tokens_out - other.tokens_out,
            self.cost_usd - other.cost_usd,
        )


def snapshot() -> Usage:
    from prometheus_client import REGISTRY

    values = {"ok": 0.0, "failed": 0.0, "in": 0.0, "out": 0.0, "cost": 0.0}
    for metric in REGISTRY.collect():
        for sample in metric.samples:
            if sample.name == "llm_requests_total":
                key = "ok" if sample.labels.get("status") == "ok" else "failed"
                values[key] += sample.value
            elif sample.name == "llm_tokens_total":
                values["in" if sample.labels.get("direction") == "input" else "out"] += sample.value
            elif sample.name == "llm_cost_usd_total":
                values["cost"] += sample.value
    return Usage(values["ok"], values["failed"], values["in"], values["out"], values["cost"])


def provider_label() -> str:
    chain = os.environ.get("LLM_PROVIDER_CHAIN", "fake") or "fake"
    model = os.environ.get("LOCAL_LLM_MODEL") or os.environ.get("REMOTE_LLM_MODEL") or ""
    return f"{chain} ({model})" if model and chain != "fake" else chain


def markdown(used: Usage, items: int, unit: str) -> str:
    per = used.cost_usd / items if items else 0.0
    return (
        f"LLM usage ({provider_label()}): {used.calls_ok:.0f} successful calls, "
        f"{used.calls_failed:.0f} failed attempts, {used.tokens_in:,.0f} input / "
        f"{used.tokens_out:,.0f} output tokens, estimated cost ${used.cost_usd:.4f} "
        f"(${per:.5f} per {unit}; prices from `config/prices.yaml`)."
    )
