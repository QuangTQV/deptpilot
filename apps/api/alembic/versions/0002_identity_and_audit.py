"""Identity, access and append-only audit.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID_PK = dict(server_default=sa.text("gen_random_uuid()"), primary_key=True)


def _created() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.create_table(
        "departments",
        sa.Column("id", pg.UUID(as_uuid=True), **UUID_PK),
        sa.Column("name", sa.String(64), nullable=False, unique=True),
        _created(),
    )
    op.execute(
        "INSERT INTO departments(name) VALUES ('HR'), ('ACCOUNTING'), ('MARKETING'), ('IT')"
    )
    role = pg.ENUM("employee", "staff", "manager", "admin", name="user_role")
    op.create_table(
        "users",
        sa.Column("id", pg.UUID(as_uuid=True), **UUID_PK),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("password_hash", sa.Text, nullable=False),
        sa.Column("department_id", pg.UUID(as_uuid=True), sa.ForeignKey("departments.id"), nullable=False),
        sa.Column("role", role, nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("telegram_user_id", sa.BigInteger, unique=True),
        _created(),
    )
    op.create_table(
        "channel_link_codes",
        sa.Column("id", pg.UUID(as_uuid=True), **UUID_PK),
        sa.Column("user_id", pg.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True)),
        _created(),
    )
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor_id", pg.UUID(as_uuid=True)),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("resource_type", sa.String(64), nullable=False),
        sa.Column("resource_id", sa.String(128)),
        sa.Column("decision", sa.String(64), nullable=False),
        sa.Column("details", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("request_id", sa.String(64)),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("row_hash", sa.String(64), nullable=False, unique=True),
    )
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_logs_actor_id", "audit_logs", ["actor_id"])
    # S5: the database itself refuses to change or remove audit rows.
    op.execute(
        """
        CREATE FUNCTION audit_logs_block_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          RAISE EXCEPTION 'audit_logs is append-only';
        END $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_logs_append_only
          BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_logs
          FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_block_change()
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'deptpilot_app') THEN
            REVOKE UPDATE, DELETE, TRUNCATE ON audit_logs FROM deptpilot_app;
            GRANT INSERT, SELECT ON audit_logs TO deptpilot_app;
          END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS audit_logs_append_only ON audit_logs")
    op.execute("DROP FUNCTION IF EXISTS audit_logs_block_change()")
    op.drop_table("audit_logs")
    op.drop_table("channel_link_codes")
    op.drop_table("users")
    op.drop_table("departments")
    op.execute("DROP TYPE IF EXISTS user_role")
