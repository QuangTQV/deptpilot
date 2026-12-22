"""Purchase orders, goods receipts, and comparing an invoice with both (ADR-0014)."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit
from app.db.session import get_sessionmaker
from app.modules.accounting import matching, normalize, rules
from app.modules.accounting.models import (
    GoodsReceipt,
    GoodsReceiptLine,
    Invoice,
    InvoiceLine,
    ItemAlias,
    PurchaseOrder,
    PurchaseOrderLine,
)
from app.observability import metrics

BILLED = ("approved", "exported")


class OrderError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class NewLine:
    description: str
    quantity: Decimal
    unit_price: Decimal
    vat_rate: Decimal | None = None


@dataclass
class Comparison:
    line_ids: list[uuid.UUID | None]
    po_id: uuid.UUID | None = None
    flags: list[str] = field(default_factory=list)
    as_json: dict[str, Any] = field(default_factory=dict)


def config() -> matching.MatchConfig:
    raw = rules.config()["matching"]
    return matching.MatchConfig(
        min_score=float(raw["min_score"]),
        ambiguity_margin=float(raw["ambiguity_margin"]),
        price_tolerance_pct=Decimal(str(raw["price_tolerance_pct"])),
        abbreviations=raw["abbreviations"],
    )


async def order_lines(
    session: AsyncSession, po_id: uuid.UUID, exclude_invoice: uuid.UUID | None = None
) -> list[matching.OrderLine]:
    """Ordered lines with quantities received and already billed on approved invoices."""
    rows = (
        await session.scalars(
            select(PurchaseOrderLine)
            .where(PurchaseOrderLine.po_id == po_id)
            .order_by(PurchaseOrderLine.line_no)
        )
    ).all()
    ids = [r.id for r in rows]
    received_rows = await session.execute(
        select(GoodsReceiptLine.po_line_id, func.sum(GoodsReceiptLine.quantity))
        .where(GoodsReceiptLine.po_line_id.in_(ids))
        .group_by(GoodsReceiptLine.po_line_id)
    )
    received = {line_id: total for line_id, total in received_rows}
    billed_query = (
        select(InvoiceLine.po_line_id, func.sum(InvoiceLine.quantity))
        .join(Invoice, Invoice.id == InvoiceLine.invoice_id)
        .where(InvoiceLine.po_line_id.in_(ids), Invoice.status.in_(BILLED))
        .group_by(InvoiceLine.po_line_id)
    )
    if exclude_invoice is not None:
        billed_query = billed_query.where(Invoice.id != exclude_invoice)
    billed = {line_id: total for line_id, total in await session.execute(billed_query)}
    return [
        matching.OrderLine(
            id=str(r.id),
            description=r.description,
            quantity=r.quantity,
            unit_price=r.unit_price,
            vat_rate=r.vat_rate,
            received=received.get(r.id) or Decimal(0),
            billed=billed.get(r.id) or Decimal(0),
        )
        for r in rows
    ]


def _plain(value: Decimal | None) -> str | None:
    return None if value is None else f"{value.normalize():f}"


async def compare(
    session: AsyncSession, invoice: Invoice, inv: rules.NormalisedInvoice, *, lock: bool = False
) -> Comparison:
    """Compare the invoice with its order. An invoice that names no order is left alone."""
    empty = Comparison([None] * len(inv.lines))
    query = select(PurchaseOrder)
    if invoice.po_linked_manually and invoice.po_id is not None:
        query = query.where(PurchaseOrder.id == invoice.po_id)
    elif inv.po_no:
        query = query.where(PurchaseOrder.po_no == inv.po_no)
    else:
        return empty
    po = await session.scalar(query.with_for_update() if lock else query)
    if po is None:
        empty.flags = [matching.PO_NOT_FOUND]
        return empty

    lines = await order_lines(session, po.id, invoice.id)
    alias_rows = await session.execute(
        select(ItemAlias.invoice_key, ItemAlias.order_key).where(
            ItemAlias.vendor_tax_code == po.vendor_tax_code
        )
    )
    aliases = {invoice_key: order_key for invoice_key, order_key in alias_rows}
    billed = [
        matching.BilledLine(ln.description, ln.quantity, ln.unit_price, ln.vat_rate)
        for ln in inv.lines
    ]
    result = matching.match(billed, lines, aliases=aliases, cfg=config())
    flags = list(result.flags)
    if inv.seller_tax_code != po.vendor_tax_code:
        flags.insert(0, matching.PO_VENDOR_MISMATCH)
    if (inv.currency or "VND") != po.currency:
        flags.insert(0, matching.PO_CURRENCY_MISMATCH)
    if not inv.lines:
        flags.append(matching.PO_LINE_INCOMPLETE)
    by_id = {ln.id: ln for ln in lines}
    out = []
    for m in result.lines:
        ordered = by_id.get(m.order_line_id or "")
        out.append(
            {
                "line": m.index,
                "po_line_id": m.order_line_id,
                "po_description": ordered.description if ordered else None,
                "source": m.source,
                "score": round(m.score, 3),
                "issues": m.issues,
                "candidates": m.candidates,
                "ordered": _plain(ordered.quantity) if ordered else None,
                "received": _plain(ordered.received) if ordered else None,
                "billed_before": _plain(ordered.billed) if ordered else None,
                "po_unit_price": _plain(ordered.unit_price) if ordered else None,
                "overcharge": _plain(m.overcharge),
            }
        )
    if not lock:
        metrics.po_match_total.labels("exception" if flags else "matched").inc()
    return Comparison(
        [uuid.UUID(m.order_line_id) if m.order_line_id else None for m in result.lines],
        po.id,
        flags,
        {
            "po_id": str(po.id),
            "po_no": po.po_no,
            "flags": flags,
            "overcharge": _plain(result.overcharge),
            "lines": out,
        },
    )


async def open_invoice_ids(
    session: AsyncSession, po: PurchaseOrder, statuses: Sequence[str]
) -> list[uuid.UUID]:
    return list(
        await session.scalars(
            select(Invoice.id).where(
                Invoice.status.in_(statuses),
                or_(Invoice.po_id == po.id, Invoice.extracted["po_no"].astext == po.po_no),
            )
        )
    )


async def create_order(
    *,
    actor_id: uuid.UUID,
    department_id: uuid.UUID,
    po_no: str,
    vendor_name: str,
    vendor_tax_code: str,
    currency: str,
    lines: list[NewLine],
) -> PurchaseOrder:
    number = normalize.po_number(po_no)
    tax_code = normalize.tax_code(vendor_tax_code)
    if number is None or tax_code is None:
        raise OrderError("invalid", "Số đơn hoặc mã số thuế không hợp lệ.")
    async with get_sessionmaker()() as session, session.begin():
        # ON CONFLICT rather than check-then-insert: two people may enter the same order.
        po_id = await session.scalar(
            insert(PurchaseOrder)
            .values(
                po_no=number,
                department_id=department_id,
                vendor_name=normalize.nfc(vendor_name).strip(),
                vendor_tax_code=tax_code,
                currency=currency,
                created_by=actor_id,
            )
            .on_conflict_do_nothing(index_elements=["po_no"])
            .returning(PurchaseOrder.id)
        )
        if po_id is None:
            raise OrderError("duplicate", f"Đơn đặt hàng {number} đã tồn tại.")
        for n, ln in enumerate(lines, start=1):
            session.add(
                PurchaseOrderLine(
                    po_id=po_id,
                    line_no=n,
                    description=normalize.nfc(ln.description).strip(),
                    quantity=ln.quantity,
                    unit_price=ln.unit_price,
                    vat_rate=ln.vat_rate,
                )
            )
        po = await session.get(PurchaseOrder, po_id)
        assert po is not None
    await audit.record(
        "order.create",
        actor_id=actor_id,
        resource_type="purchase_order",
        resource_id=str(po.id),
        decision="allow",
        details={"po_no": number, "lines": len(lines)},
    )
    return po


async def record_receipt(
    po_id: uuid.UUID, actor_id: uuid.UUID, quantities: dict[uuid.UUID, Decimal], note: str = ""
) -> GoodsReceipt:
    async with get_sessionmaker()() as session, session.begin():
        po = await session.get(PurchaseOrder, po_id, with_for_update=True)
        if po is None:
            raise OrderError("not_found", "Không tìm thấy đơn đặt hàng.")
        if po.created_by == actor_id:
            raise OrderError("same_person", "Người tạo đơn không được tự xác nhận nhận hàng.")
        lines = {uuid.UUID(ln.id): ln for ln in await order_lines(session, po_id)}
        if not quantities or set(quantities) - set(lines):
            raise OrderError("invalid", "Dòng hàng không thuộc đơn đặt hàng này.")
        for line_id, quantity in quantities.items():
            if lines[line_id].received + quantity > lines[line_id].quantity:
                raise OrderError(
                    "over_ordered", f"Nhận vượt số đã đặt: {lines[line_id].description}"
                )
        receipt = GoodsReceipt(po_id=po_id, received_by=actor_id, note=note or None)
        session.add(receipt)
        await session.flush()
        for line_id, quantity in quantities.items():
            session.add(
                GoodsReceiptLine(receipt_id=receipt.id, po_line_id=line_id, quantity=quantity)
            )
    await audit.record(
        "order.receive",
        actor_id=actor_id,
        resource_type="purchase_order",
        resource_id=str(po_id),
        decision="allow",
        details={"receipt_id": str(receipt.id), "lines": len(quantities)},
    )
    return receipt


async def save_alias(
    session: AsyncSession,
    po_id: uuid.UUID,
    po_line_id: uuid.UUID,
    invoice_description: str,
    actor_id: uuid.UUID,
) -> None:
    po = await session.get(PurchaseOrder, po_id)
    line = await session.get(PurchaseOrderLine, po_line_id)
    key = matching.item_key(invoice_description)
    if po is None or line is None or line.po_id != po_id or not key:
        raise OrderError("not_found", "Dòng hàng không thuộc đơn đặt hàng này.")
    values = {"order_key": matching.item_key(line.description), "confirmed_by": actor_id}
    await session.execute(
        insert(ItemAlias)
        .values(vendor_tax_code=po.vendor_tax_code, invoice_key=key, **values)
        .on_conflict_do_update(index_elements=["vendor_tax_code", "invoice_key"], set_=values)
    )
