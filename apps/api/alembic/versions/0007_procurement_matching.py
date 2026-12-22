"""purchase orders, goods receipts and three-way matching

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-22 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _id() -> sa.Column:
    return sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), primary_key=True)


def _created() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "purchase_orders",
        _id(),
        sa.Column("po_no", sa.String(64), nullable=False, unique=True),
        sa.Column("department_id", sa.UUID(), sa.ForeignKey("departments.id"), nullable=False),
        sa.Column("vendor_name", sa.String(255), nullable=False),
        sa.Column("vendor_tax_code", sa.String(32), nullable=False),
        sa.Column("currency", sa.String(3), server_default=sa.text("'VND'"), nullable=False),
        sa.Column("created_by", sa.UUID(), sa.ForeignKey("users.id"), nullable=False),
        _created(),
    )
    op.create_table(
        "purchase_order_lines",
        _id(),
        sa.Column(
            "po_id",
            sa.UUID(),
            sa.ForeignKey("purchase_orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("description", sa.String(500), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 3), nullable=False),
        sa.Column("unit_price", sa.Numeric(18, 2), nullable=False),
        sa.Column("vat_rate", sa.Numeric(5, 2), nullable=True),
        sa.UniqueConstraint("po_id", "line_no"),
        sa.CheckConstraint("quantity > 0", name="quantity_positive"),
    )
    op.create_table(
        "goods_receipts",
        _id(),
        sa.Column("po_id", sa.UUID(), sa.ForeignKey("purchase_orders.id"), nullable=False),
        sa.Column("received_by", sa.UUID(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("note", sa.String(255), nullable=True),
        _created(),
    )
    op.create_index("ix_goods_receipts_po_id", "goods_receipts", ["po_id"])
    op.create_table(
        "goods_receipt_lines",
        _id(),
        sa.Column(
            "receipt_id",
            sa.UUID(),
            sa.ForeignKey("goods_receipts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "po_line_id", sa.UUID(), sa.ForeignKey("purchase_order_lines.id"), nullable=False
        ),
        sa.Column("quantity", sa.Numeric(18, 3), nullable=False),
        sa.CheckConstraint("quantity > 0", name="quantity_positive"),
    )
    op.create_index("ix_goods_receipt_lines_po_line_id", "goods_receipt_lines", ["po_line_id"])
    op.create_table(
        "item_aliases",
        _id(),
        sa.Column("vendor_tax_code", sa.String(32), nullable=False),
        sa.Column("invoice_key", sa.String(500), nullable=False),
        sa.Column("order_key", sa.String(500), nullable=False),
        sa.Column("confirmed_by", sa.UUID(), sa.ForeignKey("users.id"), nullable=False),
        _created(),
        sa.UniqueConstraint("vendor_tax_code", "invoice_key"),
    )
    op.add_column("invoices", sa.Column("po_id", sa.UUID(), sa.ForeignKey("purchase_orders.id")))
    op.add_column(
        "invoices",
        sa.Column(
            "po_linked_manually", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.add_column(
        "invoices",
        sa.Column(
            "match",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.create_index("ix_invoices_po_id", "invoices", ["po_id"])
    op.add_column(
        "invoice_lines",
        sa.Column("po_line_id", sa.UUID(), sa.ForeignKey("purchase_order_lines.id")),
    )
    op.create_index("ix_invoice_lines_po_line_id", "invoice_lines", ["po_line_id"])


def downgrade() -> None:
    op.drop_column("invoice_lines", "po_line_id")
    op.drop_column("invoices", "match")
    op.drop_column("invoices", "po_linked_manually")
    op.drop_column("invoices", "po_id")
    op.drop_table("item_aliases")
    op.drop_table("goods_receipt_lines")
    op.drop_table("goods_receipts")
    op.drop_table("purchase_order_lines")
    op.drop_table("purchase_orders")
