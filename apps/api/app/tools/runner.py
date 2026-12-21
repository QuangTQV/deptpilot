"""ToolRunner.execute (spec 4.4): validate → authorise → (confirm?) → run → wrap."""

import json
import time
import uuid
from typing import Any

from pydantic import ValidationError

from app.core.crypto import canonical_json, sha256_hex
from app.db.models import ToolCallRecord
from app.db.session import get_sessionmaker
from app.observability import metrics
from app.rbac.guard import check
from app.tools import approvals
from app.tools.base import ToolContext, ToolInputError, ToolResult
from app.tools.registry import ToolRegistry

MAX_RESULT_CHARS = 6000


def truncate(data: dict[str, Any], limit: int = MAX_RESULT_CHARS) -> dict[str, Any]:
    """Deterministic size cap: same input, same cut."""
    text = canonical_json(data)
    if len(text) <= limit:
        return data
    return {"truncated": True, "preview": text[:limit]}


async def _record(
    job_id: uuid.UUID | None,
    tool: str,
    args_hash: str,
    status: str,
    started: float,
    error: str | None = None,
) -> None:
    metrics.tool_calls_total.labels(tool, status).inc()
    async with get_sessionmaker()() as session, session.begin():
        session.add(
            ToolCallRecord(
                job_id=job_id,
                tool_name=tool,
                args_hash=args_hash,
                status=status,
                duration_ms=int((time.perf_counter() - started) * 1000),
                error=error,
            )
        )


class ToolRunner:
    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry

    async def execute(self, ctx: ToolContext, name: str, raw_args: dict[str, Any]) -> ToolResult:
        started = time.perf_counter()
        args_hash = sha256_hex(canonical_json(raw_args))
        tool = self.registry.get(name)
        if tool is None or tool not in self.registry.tools_for(ctx.user):
            await _record(ctx.job_id, name[:64], args_hash, "unknown_tool", started)
            return ToolResult("error", {"error": f"Unknown tool {name!r}"})
        try:
            args = tool.InputModel.model_validate(raw_args)
        except ValidationError as exc:
            await _record(ctx.job_id, name, args_hash, "invalid_args", started)
            fields = sorted({".".join(str(p) for p in e["loc"]) or "(root)" for e in exc.errors()})
            return ToolResult("error", {"error": "Invalid arguments: " + ", ".join(fields)})

        resource = await tool.resource(ctx, args)
        decision = await check(ctx.user, tool.permission, resource, action="tool.authorize")
        if not decision.allow:
            await _record(ctx.job_id, name, args_hash, "denied", started, decision.reason)
            return ToolResult("denied", {"error": "Not allowed", "reason": decision.reason})

        if tool.requires_confirmation:
            try:
                summary = await tool.prepare(ctx, args)
            except ToolInputError as exc:
                await _record(ctx.job_id, name, args_hash, "rejected_input", started)
                return ToolResult("error", {"error": str(exc)})
            approval = await approvals.create(
                user=ctx.user,
                tool_name=name,
                args=args.model_dump(mode="json"),
                summary=summary,
                confirm_by=tool.confirm_by,
                resource=resource,
            )
            await _record(ctx.job_id, name, args_hash, "pending_confirmation", started)
            return ToolResult(
                "pending_confirmation",
                {
                    "status": "pending_confirmation",
                    "approval_id": str(approval.id),
                    "summary": summary,
                    "hash_prefix": approval.payload_hash[:12],
                    "note": "Nothing has been done yet. A person must confirm it first.",
                },
                approval_id=approval.id,
            )

        try:
            data = await tool.run(ctx, args)
        except ToolInputError as exc:
            await _record(ctx.job_id, name, args_hash, "rejected_input", started)
            return ToolResult("error", {"error": str(exc)})
        await _record(ctx.job_id, name, args_hash, "ok", started)
        return ToolResult("ok", truncate(data))


def result_text(result: ToolResult) -> str:
    return json.dumps({"status": result.status, **result.data}, ensure_ascii=False, default=str)
