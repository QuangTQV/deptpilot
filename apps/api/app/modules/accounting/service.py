"""Invoice workflow (spec 6.1): intake, processing, review, decision, export."""

import asyncio
import csv
import io
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select

from app.core import audit, queue
from app.core.crypto import canonical_json, encrypt_text, sha256_hex
from app.core.storage import get_store
from app.db.models import Department
from app.db.session import get_sessionmaker
from app.llm.gateway import LLMGateway
from app.modules.accounting import extraction, ocr, rules
from app.modules.accounting.models import ExpenseLimit, Invoice, InvoiceLine
from app.observability import metrics

PROCESS_TASK = "deptpilot.process_invoice"
REVIEWABLE = ("needs_review", "validated")
# A reviewer may approve despite these (judgement calls); every other flag must be fixed.
ACKNOWLEDGEABLE = ("OVER_LIMIT", "LOW_CONFIDENCE", "DATE_TOO_OLD")
CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


class InvoiceError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


async def accounting_department_id() -> uuid.UUID:
    async with get_sessionmaker()() as session:
        dept = await session.scalar(select(Department.id).where(Department.name == "ACCOUNTING"))
    assert dept is not None, "ACCOUNTING department missing (migration 0002 seeds it)"
    return dept


def check_upload(file_name: str, size: int) -> str:
    cfg = rules.config()
    ext = "." + file_name.lower().rsplit(".", 1)[-1] if "." in file_name else ""
    if ext not in cfg["allowed_extensions"]:
        raise InvoiceError("unsupported_type", "Chỉ nhận PDF, PNG hoặc JPG.")
    if size > int(cfg["max_upload_bytes"]):
        raise InvoiceError("too_large", "File quá lớn.")
    return ext


def stage(file_name: str, data: bytes) -> str:
    """Store an upload before it becomes an invoice (chat uploads wait for confirmation)."""
    ext = check_upload(file_name, len(data))
    key = f"staging/{uuid.uuid4().hex}{ext}"
    get_store().put(key, data, CONTENT_TYPES[ext])
    return key


async def create(
    uploader_id: uuid.UUID, department_id: uuid.UUID, file_name: str, file_key: str
) -> Invoice:
    async with get_sessionmaker()() as session, session.begin():
        invoice = Invoice(
            uploader_id=uploader_id,
            department_id=department_id,
            file_key=file_key,
            file_name=file_name[:255],
            status="uploaded",
        )
        session.add(invoice)
    await audit.record(
        "invoice.upload",
        actor_id=uploader_id,
        resource_type="invoice",
        resource_id=str(invoice.id),
        decision="allow",
        details={"file_name": invoice.file_name},
    )
    queue.send(PROCESS_TASK, [str(invoice.id)])
    return invoice


async def _limit(department_id: uuid.UUID) -> Decimal | None:
    async with get_sessionmaker()() as session:
        return await session.scalar(
            select(ExpenseLimit.max_amount_per_invoice).where(
                ExpenseLimit.department_id == department_id, ExpenseLimit.category.is_(None)
            )
        )


async def _is_duplicate(key: str | None, invoice_id: uuid.UUID) -> bool:
    if key is None:
        return False
    async with get_sessionmaker()() as session:
        other = await session.scalar(
            select(Invoice.id).where(Invoice.dedupe_key == key, Invoice.id != invoice_id)
        )
    return other is not None


def fields_hash(extracted: dict[str, Any]) -> str:
    """Binds a decision to the exact field values the reviewer saw."""
    return sha256_hex(canonical_json(extracted))


async def _apply(
    invoice_id: uuid.UUID, inv: rules.NormalisedInvoice, today: date, extra: dict[str, Any]
) -> list[str]:
    key = rules.dedupe_key(inv)
    duplicate = await _is_duplicate(key, invoice_id)
    async with get_sessionmaker()() as session:
        dept = await session.scalar(select(Invoice.department_id).where(Invoice.id == invoice_id))
    assert dept is not None
    flags = rules.validate(inv, today=today, duplicate=duplicate, limit=await _limit(dept))
    data = extraction.as_json(inv)
    async with get_sessionmaker()() as session, session.begin():
        invoice = await session.get(Invoice, invoice_id, with_for_update=True)
        assert invoice is not None
        invoice.extracted = data
        invoice.confidence = inv.confidence
        invoice.validation = {"flags": flags, "checked_at": datetime.now(UTC).isoformat()}
        invoice.vendor_tax_code = inv.seller_tax_code
        invoice.invoice_no = inv.invoice_no
        invoice.invoice_series = inv.invoice_series
        invoice.issue_date = inv.issue_date
        invoice.total_amount = inv.total_amount
        invoice.currency = inv.currency
        invoice.dedupe_key = None if duplicate else key
        invoice.status = "validated" if not flags else "needs_review"
        metrics.invoice_processed_total.labels(invoice.status).inc()
        for name, value in extra.items():
            setattr(invoice, name, value)
        await session.execute(delete(InvoiceLine).where(InvoiceLine.invoice_id == invoice_id))
        for ln in inv.lines:
            session.add(
                InvoiceLine(
                    invoice_id=invoice_id,
                    description=ln.description,
                    quantity=ln.quantity,
                    unit_price=ln.unit_price,
                    amount=ln.amount,
                    vat_rate=ln.vat_rate,
                )
            )
    return flags


async def process(invoice_id: uuid.UUID, gateway: LLMGateway, today: date | None = None) -> str:
    """Runs in the worker. Idempotent: only an ``uploaded`` invoice is claimed."""
    today = today or date.today()
    async with get_sessionmaker()() as session, session.begin():
        invoice = await session.get(Invoice, invoice_id, with_for_update=True)
        if invoice is None or invoice.status != "uploaded":
            return invoice.status if invoice else "missing"
        invoice.status = "processing"
        file_key, file_name = invoice.file_key, invoice.file_name
    try:
        data = await asyncio.to_thread(get_store().get, file_key)
        text = await asyncio.to_thread(ocr.extract_text, file_name, data)
        raw = await extraction.extract(text.text, gateway)
        inv = extraction.normalise(raw)
        flags = await _apply(
            invoice_id,
            inv,
            today,
            {
                "source_type": text.source_type,
                "ocr_text_encrypted": encrypt_text(text.text),
            },
        )
    except Exception as exc:
        async with get_sessionmaker()() as session, session.begin():
            invoice = await session.get(Invoice, invoice_id)
            assert invoice is not None
            invoice.status = "failed"
            metrics.invoice_processed_total.labels("failed").inc()
            invoice.error = type(exc).__name__[:255]
        await audit.record(
            "invoice.process",
            resource_type="invoice",
            resource_id=str(invoice_id),
            decision="failed",
            details={"error": type(exc).__name__},
        )
        raise
    await audit.record(
        "invoice.process",
        resource_type="invoice",
        resource_id=str(invoice_id),
        decision="needs_review" if flags else "validated",
        details={"flags": flags},
    )
    return "needs_review" if flags else "validated"


EDITABLE = {
    "invoice_no",
    "invoice_series",
    "issue_date",
    "seller_name",
    "seller_tax_code",
    "buyer_name",
    "buyer_tax_code",
    "currency",
    "subtotal",
    "vat_amount",
    "total_amount",
    "lines",
}


async def edit(
    invoice_id: uuid.UUID, editor_id: uuid.UUID, changes: dict[str, Any], today: date | None = None
) -> list[str]:
    unknown = set(changes) - EDITABLE
    if unknown:
        raise InvoiceError("unknown_field", f"Không sửa được trường: {', '.join(sorted(unknown))}")
    async with get_sessionmaker()() as session:
        invoice = await session.get(Invoice, invoice_id)
    if invoice is None:
        raise InvoiceError("not_found", "Không tìm thấy hóa đơn.")
    if invoice.status not in REVIEWABLE:
        raise InvoiceError("not_reviewable", "Hóa đơn không ở trạng thái chờ duyệt.")
    data = {**invoice.extracted, **changes}
    confidence = dict(invoice.confidence)
    for name in changes:
        confidence[name] = 1.0  # a human typed it
    inv = extraction.from_json(data, confidence)
    for name in sorted(changes):
        await audit.record(
            "invoice.edit",
            actor_id=editor_id,
            resource_type="invoice",
            resource_id=str(invoice_id),
            decision="allow",
            details={"field": name},
        )
    return await _apply(invoice_id, inv, today or date.today(), {})


async def decide(
    invoice_id: uuid.UUID,
    reviewer_id: uuid.UUID,
    *,
    approve: bool,
    expected_hash: str,
    reason: str = "",
) -> Invoice:
    async with get_sessionmaker()() as session, session.begin():
        invoice = await session.get(Invoice, invoice_id, with_for_update=True)
        if invoice is None:
            raise InvoiceError("not_found", "Không tìm thấy hóa đơn.")
        if invoice.status not in REVIEWABLE:
            raise InvoiceError("not_reviewable", "Hóa đơn đã được xử lý.")
        if fields_hash(invoice.extracted) != expected_hash:
            raise InvoiceError("changed", "Hóa đơn đã bị sửa sau khi yêu cầu duyệt; hãy xem lại.")
        blocking = [
            f for f in invoice.validation.get("flags", []) if not f.startswith(ACKNOWLEDGEABLE)
        ]
        if approve and blocking:
            raise InvoiceError("blocking_flags", "Còn lỗi phải sửa: " + ", ".join(blocking))
        invoice.status = "approved" if approve else "rejected"
        invoice.reviewed_by = reviewer_id
        invoice.reviewed_at = datetime.now(UTC)
        if not approve:
            invoice.dedupe_key = None  # a rejected invoice may be resubmitted
    await audit.record(
        "invoice.decide",
        actor_id=reviewer_id,
        resource_type="invoice",
        resource_id=str(invoice_id),
        decision=invoice.status,
        details={"flags": invoice.validation.get("flags", []), "reason": reason[:200]},
    )
    return invoice


EXPORT_COLUMNS = [
    "invoice_no",
    "invoice_series",
    "issue_date",
    "seller_tax_code",
    "seller_name",
    "total_amount",
    "currency",
    "file_name",
]


def safe_cell(value: object) -> str:
    """CSV/XLSX formula injection guard: cells starting with = + - @ (or tab/CR) are
    prefixed with an apostrophe so spreadsheets show them as text."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


async def export(
    invoice_ids: list[uuid.UUID] | None, actor_id: uuid.UUID, fmt: str = "csv"
) -> dict[str, Any]:
    async with get_sessionmaker()() as session, session.begin():
        query = select(Invoice).where(Invoice.status == "approved").with_for_update()
        if invoice_ids:
            query = query.where(Invoice.id.in_(invoice_ids))
        invoices = (await session.scalars(query.order_by(Invoice.issue_date))).all()
        if not invoices:
            raise InvoiceError("nothing_to_export", "Không có hóa đơn đã duyệt để xuất.")
        rows = [
            [safe_cell({**i.extracted, "file_name": i.file_name}.get(c)) for c in EXPORT_COLUMNS]
            for i in invoices
        ]
        now = datetime.now(UTC)
        for invoice in invoices:
            invoice.status = "exported"
            invoice.exported_at = now
        ids = [str(i.id) for i in invoices]
    key = f"exports/{uuid.uuid4().hex}.{fmt}"
    get_store().put(
        key,
        _render(rows, fmt),
        "text/csv"
        if fmt == "csv"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    await audit.record(
        "invoice.export",
        actor_id=actor_id,
        resource_type="export",
        resource_id=key,
        decision="allow",
        details={"count": len(ids), "format": fmt},
    )
    return {"key": key, "count": len(ids), "invoice_ids": ids}


def _render(rows: list[list[str]], fmt: str) -> bytes:
    if fmt == "xlsx":
        from openpyxl import Workbook

        book = Workbook()
        sheet = book.active
        assert sheet is not None
        sheet.append(EXPORT_COLUMNS)
        for row in rows:
            sheet.append(row)
        out = io.BytesIO()
        book.save(out)
        return out.getvalue()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(EXPORT_COLUMNS)
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8-sig")
