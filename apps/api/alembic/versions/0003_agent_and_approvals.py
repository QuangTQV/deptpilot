"""Conversations, agent jobs, tool call metadata and approvals.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _id() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()"))


def _created() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def _fk(name: str, table: str, nullable: bool = False) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, pg.UUID(as_uuid=True), sa.ForeignKey(f"{table}.id"), nullable=nullable)


def upgrade() -> None:
    op.create_table("conversations", _id(), _fk("user_id", "users"),
                    sa.Column("channel", sa.String(32), nullable=False), _created())
    op.create_table("messages", _id(), _fk("conversation_id", "conversations"),
                    sa.Column("role", sa.String(16), nullable=False),
                    sa.Column("content_encrypted", sa.Text, nullable=False),
                    sa.Column("trace_id", sa.String(64)), _created())
    op.create_table("agent_jobs", _id(), _fk("user_id", "users"), _fk("conversation_id", "conversations"),
                    sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
                    sa.Column("input_encrypted", sa.Text, nullable=False),
                    sa.Column("result_encrypted", sa.Text),
                    sa.Column("error", sa.String(64)),
                    sa.Column("request_id", sa.String(64)), _created(),
                    sa.Column("started_at", sa.DateTime(timezone=True)),
                    sa.Column("finished_at", sa.DateTime(timezone=True)))
    op.create_index("ix_agent_jobs_status", "agent_jobs", ["status"])
    op.create_table("tool_calls", _id(), _fk("job_id", "agent_jobs", nullable=True),
                    sa.Column("tool_name", sa.String(64), nullable=False),
                    sa.Column("args_hash", sa.String(64), nullable=False),
                    sa.Column("status", sa.String(32), nullable=False),
                    sa.Column("duration_ms", sa.BigInteger, nullable=False, server_default="0"),
                    sa.Column("error", sa.String(64)), _created())
    op.create_table("approvals", _id(), _fk("requester_id", "users"),
                    sa.Column("tool_name", sa.String(64), nullable=False),
                    sa.Column("payload_encrypted", sa.Text, nullable=False),
                    sa.Column("payload_hash", sa.String(64), nullable=False),
                    sa.Column("summary", sa.Text, nullable=False),
                    sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
                    sa.Column("confirm_by", sa.String(64), nullable=False),
                    sa.Column("resource_department_id", pg.UUID(as_uuid=True)),
                    sa.Column("idempotency_key", sa.String(64), nullable=False, unique=True),
                    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
                    sa.Column("decided_by", pg.UUID(as_uuid=True)),
                    sa.Column("decided_at", sa.DateTime(timezone=True)),
                    sa.Column("executed_at", sa.DateTime(timezone=True)),
                    sa.Column("result_summary", sa.Text), _created())
    op.create_index("ix_approvals_status", "approvals", ["status"])


def downgrade() -> None:
    for table in ("approvals", "tool_calls", "agent_jobs", "messages", "conversations"):
        op.drop_table(table)
