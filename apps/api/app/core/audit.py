"""Append-only, hash-chained audit log (S5).

Each row stores ``row_hash = sha256(prev_hash || canonical_row)``. Rows are written in
their own short transaction (so a denied request that rolls back is still audited),
serialised with an advisory lock so the chain has no forks. The database also refuses
UPDATE and DELETE on the table (migration 0002).
"""

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import canonical_json
from app.core.request_context import get_request_id
from app.db.models import AuditLog
from app.db.session import get_sessionmaker

GENESIS = "0" * 64
_LOCK_KEY = 7_420_001


def canonical_row(
    *,
    ts: datetime,
    actor_id: uuid.UUID | None,
    action: str,
    resource_type: str,
    resource_id: str | None,
    decision: str,
    details: dict[str, Any],
    request_id: str | None,
) -> str:
    return canonical_json(
        {
            "ts": ts.astimezone(UTC).isoformat(),
            "actor_id": str(actor_id) if actor_id else None,
            "action": action,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "decision": decision,
            "details": details,
            "request_id": request_id,
        }
    )


def chain_hash(prev_hash: str, canonical: str) -> str:
    return hashlib.sha256((prev_hash + canonical).encode()).hexdigest()


async def record(
    action: str,
    *,
    resource_type: str,
    decision: str,
    actor_id: uuid.UUID | None = None,
    resource_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Append one audit entry. ``details`` must hold metadata only, never content (S8)."""
    details = details or {}
    request_id = get_request_id()
    ts = datetime.now(UTC).replace(microsecond=0)
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
        prev = await session.scalar(select(AuditLog.row_hash).order_by(AuditLog.id.desc()).limit(1))
        prev_hash = prev or GENESIS
        canonical = canonical_row(
            ts=ts,
            actor_id=actor_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            decision=decision,
            details=details,
            request_id=request_id,
        )
        session.add(
            AuditLog(
                ts=ts,
                actor_id=actor_id,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                decision=decision,
                details=details,
                request_id=request_id,
                prev_hash=prev_hash,
                row_hash=chain_hash(prev_hash, canonical),
            )
        )


@dataclass(frozen=True)
class ChainReport:
    ok: bool
    checked: int
    first_break_id: int | None = None


async def verify_chain(session: AsyncSession, batch: int = 1000) -> ChainReport:
    prev_hash = GENESIS
    checked = 0
    last_id = 0
    while True:
        rows = (
            await session.scalars(
                select(AuditLog).where(AuditLog.id > last_id).order_by(AuditLog.id).limit(batch)
            )
        ).all()
        if not rows:
            return ChainReport(True, checked)
        for row in rows:
            canonical = canonical_row(
                ts=row.ts,
                actor_id=row.actor_id,
                action=row.action,
                resource_type=row.resource_type,
                resource_id=row.resource_id,
                decision=row.decision,
                details=row.details,
                request_id=row.request_id,
            )
            if row.prev_hash != prev_hash or row.row_hash != chain_hash(prev_hash, canonical):
                return ChainReport(False, checked, row.id)
            prev_hash = row.row_hash
            checked += 1
            last_id = row.id
