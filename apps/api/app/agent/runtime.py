"""Agent loop with step, token and wall-clock budgets (spec 4.6)."""

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from app.agent.untrusted import UNTRUSTED_RULE, wrap
from app.llm.gateway import LLMGateway, Sensitivity
from app.llm.types import Block, ChatRequest, Message
from app.observability import metrics
from app.rbac.policy import Principal
from app.tools.base import ToolContext
from app.tools.registry import ToolRegistry
from app.tools.runner import ToolRunner, result_text

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You are DeptPilot, an assistant for employees of one company. Answer in the user's "
    "language (usually Vietnamese), briefly. Use the tools for any company data; never "
    "invent numbers, dates or policy text. Side-effect tools only create a request that a "
    "person must confirm: say so, and never claim something was done before confirmation. "
    + UNTRUSTED_RULE
)

Event = dict[str, Any]
EventSink = Callable[[Event], Awaitable[None]]


class StepLimitExceeded(RuntimeError):
    pass


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class Budget:
    max_steps: int = 6
    max_tokens: int = 20_000
    timeout_s: float = 90.0


@dataclass
class AgentResult:
    text: str
    steps: int
    tokens: int
    approvals: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)


async def _noop(_: Event) -> None:
    return None


async def run_agent(
    *,
    user: Principal,
    text: str,
    gateway: LLMGateway,
    registry: ToolRegistry,
    history: list[Message] | None = None,
    task: str = "chat_default",
    budget: Budget | None = None,
    job_id: uuid.UUID | None = None,
    sensitivity: Sensitivity = "normal",
    on_event: EventSink = _noop,
) -> AgentResult:
    budget = budget or Budget()
    return await asyncio.wait_for(
        _loop(
            user,
            text,
            gateway,
            registry,
            history or [],
            task,
            budget,
            job_id,
            sensitivity,
            on_event,
        ),
        timeout=budget.timeout_s,
    )


async def _loop(
    user: Principal,
    text: str,
    gateway: LLMGateway,
    registry: ToolRegistry,
    history: list[Message],
    task: str,
    budget: Budget,
    job_id: uuid.UUID | None,
    sensitivity: Sensitivity,
    on_event: EventSink,
) -> AgentResult:
    runner = ToolRunner(registry)
    tools = registry.specs_for(user)  # only what this user may use (S1)
    ctx = ToolContext(user=user, job_id=job_id)
    messages = [
        Message("system", [Block(type="text", text=SYSTEM_PROMPT)]),
        *history,
        Message("user", [Block(type="text", text=text)]),
    ]
    tokens = 0
    approvals: list[str] = []
    used: list[str] = []
    started = time.perf_counter()
    for step in range(1, budget.max_steps + 1):
        await on_event({"type": "step", "step": step})
        response = await gateway.chat(
            task, ChatRequest(messages=messages, tools=tools or None), sensitivity=sensitivity
        )
        tokens += response.usage.input_tokens + response.usage.output_tokens
        if tokens > budget.max_tokens:
            metrics.agent_steps.labels(task).observe(step)
            raise BudgetExceeded("token budget exceeded")
        calls = [b for b in response.content if b.type == "tool_use"]
        messages.append(Message("assistant", response.content))
        if not calls:
            final = "".join(b.text or "" for b in response.content if b.type == "text").strip()
            metrics.agent_steps.labels(task).observe(step)
            logger.info(
                "agent finished",
                extra={
                    "event": "agent_done",
                    "latency_ms": int((time.perf_counter() - started) * 1000),
                },
            )
            return AgentResult(final, step, tokens, approvals, used)
        results: list[Block] = []
        for call in calls:
            name = call.name or ""
            await on_event({"type": "tool", "tool": name})
            result = await runner.execute(ctx, name, call.input or {})
            used.append(name)
            if result.approval_id is not None:
                approvals.append(str(result.approval_id))
                await on_event(
                    {
                        "type": "approval",
                        "approval_id": str(result.approval_id),
                        "summary": result.data.get("summary"),
                        "hash_prefix": result.data.get("hash_prefix"),
                    }
                )
            results.append(
                Block(
                    type="tool_result",
                    tool_use_id=call.tool_use_id,
                    text=wrap(f"tool:{name}", result_text(result)),
                    is_error=result.status in ("error", "denied"),
                )
            )
        messages.append(Message("user", results))
    metrics.agent_steps.labels(task).observe(budget.max_steps)
    raise StepLimitExceeded(f"no final answer after {budget.max_steps} steps")
