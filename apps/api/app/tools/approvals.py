"""Human-in-the-loop confirmation bound to the exact payload (spec 4.5, S2/S3).

1. canonical = sorted-key JSON of {tool, args, requester}; payload_hash = sha256(canonical).
2. The encrypted canonical payload and its hash are stored; status ``pending``; 15 minutes.
3. Confirm: one atomic UPDATE ... WHERE status='pending' AND expires_at > now() wins.
4. Execute: decrypt, recompute the hash, compare in constant time, run the stored payload.
"""

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update

from app.core import audit
from app.core.crypto import constant_time_equal, decrypt_text, encrypt_text
from app.db.models import Approval
from app.db.session import get_sessionmaker
from app.observability import metrics
from app.rbac.policy import Principal, Resource, authorize
from app.rbac.principals import load_principal
from app.tools.base import ToolContext
from app.tools.registry import ToolRegistry

APPROVAL_TTL = timedelta(minutes=15)


def canonical_payload(tool: str, args: dict[str, Any], requester: uuid.UUID) -> str:
    return json.dumps(
        {"tool": tool, "args": args, "requester": str(requester)},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )


def payload_hash(canonical: str) -> str:
    return hashlib.sha256(canonical.encode()).hexdigest()


async def create(
    *,
    user: Principal,
    tool_name: str,
    args: dict[str, Any],
    summary: str,
    confirm_by: str,
    resource: Resource | None,
) -> Approval:
    canonical = canonical_payload(tool_name, args, user.id)
    digest = payload_hash(canonical)
    async with get_sessionmaker()() as session, session.begin():
        approval = Approval(
            requester_id=user.id,
            tool_name=tool_name,
            payload_encrypted=encrypt_text(canonical),
            payload_hash=digest,
            summary=summary,
            confirm_by=confirm_by,
            resource_department_id=resource.department_id if resource else None,
            idempotency_key=uuid.uuid4().hex,
            expires_at=datetime.now(UTC) + APPROVAL_TTL,
        )
        session.add(approval)
    metrics.approvals_total.labels("pending").inc()
    await audit.record(
        "approval.create",
        actor_id=user.id,
        resource_type="approval",
        resource_id=str(approval.id),
        decision="pending",
        details={"tool": tool_name, "hash_prefix": digest[:12]},
    )
    return approval


def may_decide(approval: Approval, user: Principal) -> bool:
    if approval.confirm_by == "requester":
        return user.id == approval.requester_id and user.is_active
    if approval.confirm_by.startswith("permission:"):
        permission = approval.confirm_by.split(":", 1)[1]
        resource = Resource(
            "approval", department_id=approval.resource_department_id, id=str(approval.id)
        )
        return authorize(user, permission, resource).allow
    return False


@dataclass
class Outcome:
    status: str  # executed | failed | rejected | expired | conflict | forbidden | not_found
    message: str
    result: dict[str, Any] | None = None


async def decide(
    approval_id: uuid.UUID, user: Principal, *, approve: bool, registry: ToolRegistry
) -> Outcome:
    async with get_sessionmaker()() as session:
        approval = await session.get(Approval, approval_id)
    if approval is None:
        return Outcome("not_found", "Approval not found")
    allowed = may_decide(approval, user)
    await audit.record(
        "approval.decide",
        actor_id=user.id,
        resource_type="approval",
        resource_id=str(approval_id),
        decision=("approve" if approve else "reject") if allowed else "deny",
        details={"tool": approval.tool_name, "confirm_by": approval.confirm_by},
    )
    if not allowed:
        return Outcome("forbidden", "You may not decide this approval")

    now = datetime.now(UTC)
    new_status = "approved" if approve else "rejected"
    async with get_sessionmaker()() as session, session.begin():
        won = await session.scalar(
            update(Approval)
            .where(
                Approval.id == approval_id,
                Approval.status == "pending",
                Approval.expires_at > now,
            )
            .values(status=new_status, decided_by=user.id, decided_at=now)
            .returning(Approval.id)
        )
    if won is None:
        return await _not_pending(approval_id)
    metrics.approvals_total.labels(new_status).inc()
    if not approve:
        return Outcome("rejected", "Rejected")
    return await _execute(approval_id, user, registry)


async def _not_pending(approval_id: uuid.UUID) -> Outcome:
    now = datetime.now(UTC)
    async with get_sessionmaker()() as session, session.begin():
        expired = await session.scalar(
            update(Approval)
            .where(Approval.id == approval_id, Approval.status == "pending")
            .where(Approval.expires_at <= now)
            .values(status="expired")
            .returning(Approval.id)
        )
    if expired is not None:
        metrics.approvals_total.labels("expired").inc()
        return Outcome("expired", "This confirmation has expired")
    return Outcome("conflict", "This confirmation was already used")


async def _finish(approval_id: uuid.UUID, status: str, summary: str) -> None:
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(
            update(Approval)
            .where(Approval.id == approval_id, Approval.status == "approved")
            .values(status=status, executed_at=datetime.now(UTC), result_summary=summary[:500])
        )
    metrics.approvals_total.labels(status).inc()


async def _execute(approval_id: uuid.UUID, confirmer: Principal, registry: ToolRegistry) -> Outcome:
    async with get_sessionmaker()() as session:
        approval = (await session.scalars(select(Approval).where(Approval.id == approval_id))).one()
        requester = await load_principal(session, approval.requester_id)
    canonical = decrypt_text(approval.payload_encrypted)
    if not constant_time_equal(payload_hash(canonical), approval.payload_hash):
        await _finish(approval_id, "failed", "hash_mismatch")
        await audit.record(
            "tool.execute",
            actor_id=confirmer.id,
            resource_type="approval",
            resource_id=str(approval_id),
            decision="hash_mismatch",
            details={"tool": approval.tool_name},
        )
        return Outcome("failed", "The stored request was altered; nothing was done")

    payload = json.loads(canonical)
    tool = registry.get(payload["tool"])
    if tool is None or requester is None or str(requester.id) != payload["requester"]:
        await _finish(approval_id, "failed", "invalid_payload")
        return Outcome("failed", "The stored request is no longer valid")
    args = tool.InputModel.model_validate(payload["args"])
    try:
        result = await tool.run(ToolContext(user=requester, confirmed_by=confirmer), args)
    except Exception as exc:  # the tool failed; record it, never retry automatically
        await _finish(approval_id, "failed", type(exc).__name__)
        await audit.record(
            "tool.execute",
            actor_id=confirmer.id,
            resource_type="approval",
            resource_id=str(approval_id),
            decision="failed",
            details={"tool": tool.name, "error": type(exc).__name__},
        )
        metrics.tool_calls_total.labels(tool.name, "failed").inc()
        return Outcome("failed", "The action failed")
    await _finish(approval_id, "executed", str(result.get("summary", "done")))
    await audit.record(
        "tool.execute",
        actor_id=confirmer.id,
        resource_type="approval",
        resource_id=str(approval_id),
        decision="executed",
        details={"tool": tool.name, "requester": str(requester.id)},
    )
    metrics.tool_calls_total.labels(tool.name, "executed").inc()
    return Outcome("executed", str(result.get("summary", "Done")), result)
