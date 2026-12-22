"""Accounting tools (spec 6.3). Side effects need confirmation; reviews need ACCOUNTING."""

import uuid
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db.session import get_sessionmaker
from app.modules.accounting import service
from app.modules.accounting.models import Invoice
from app.rbac.policy import Resource, authorize
from app.tools.base import Tool, ToolContext, ToolInputError
from app.tools.registry import registry


async def _invoice(invoice_id: uuid.UUID) -> Invoice:
    async with get_sessionmaker()() as session:
        invoice = await session.get(Invoice, invoice_id)
    if invoice is None:
        raise ToolInputError("Không tìm thấy hóa đơn.")
    return invoice


async def _accounting(
    kind: str, owner_id: uuid.UUID | None = None, record_id: uuid.UUID | None = None
) -> Resource:
    return Resource(
        kind,
        department_id=await service.accounting_department_id(),
        owner_id=owner_id,
        id=str(record_id) if record_id else None,
    )


class UploadIn(BaseModel):
    staged_key: str = Field(pattern=r"^staging/[0-9a-f]{32}\.(pdf|png|jpg|jpeg)$")
    file_name: str = Field(min_length=1, max_length=255)


class UploadInvoice(Tool):
    name: ClassVar[str] = "upload_invoice"
    description: ClassVar[str] = (
        "Gửi một hóa đơn người dùng vừa tải lên vào quy trình xử lý của phòng kế toán."
    )
    InputModel: ClassVar[type[BaseModel]] = UploadIn
    risk = "write"
    permission: ClassVar[str] = "invoice:upload"

    async def prepare(self, ctx: ToolContext, args: BaseModel) -> str:
        assert isinstance(args, UploadIn)
        return f"Gửi hóa đơn {args.file_name} cho phòng kế toán xử lý."

    async def run(self, ctx: ToolContext, args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, UploadIn)
        invoice = await service.create(
            ctx.user.id, ctx.user.department_id, args.file_name, args.staged_key
        )
        return {"summary": "Đã gửi hóa đơn, hệ thống đang xử lý.", "invoice_id": str(invoice.id)}


class InvoiceRef(BaseModel):
    invoice_id: uuid.UUID


class GetInvoiceStatus(Tool):
    name: ClassVar[str] = "get_invoice_status"
    description: ClassVar[str] = "Xem trạng thái và các cảnh báo của một hóa đơn."
    InputModel: ClassVar[type[BaseModel]] = InvoiceRef
    risk = "read"
    permission: ClassVar[str] = "invoice:read"

    async def resource(self, ctx: ToolContext, args: BaseModel) -> Resource | None:
        assert isinstance(args, InvoiceRef)
        invoice = await _invoice(args.invoice_id)
        return await _accounting("invoice", invoice.uploader_id, invoice.id)

    async def run(self, ctx: ToolContext, args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, InvoiceRef)
        invoice = await _invoice(args.invoice_id)
        return {
            "invoice_id": str(invoice.id),
            "status": invoice.status,
            "flags": invoice.validation.get("flags", []),
            "invoice_no": invoice.invoice_no,
            "total_amount": str(invoice.total_amount) if invoice.total_amount else None,
        }


class CheckInvoiceMatch(GetInvoiceStatus):
    name: ClassVar[str] = "check_invoice_match"
    description: ClassVar[str] = (
        "Đối chiếu một hóa đơn với đơn đặt hàng và số lượng đã nhận: dòng nào lệch giá, tính dư "
        "số lượng hoặc không có trong đơn, và số tiền có nguy cơ trả dư."
    )

    async def run(self, ctx: ToolContext, args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, InvoiceRef)
        invoice = await _invoice(args.invoice_id)
        if not invoice.match:
            return {"summary": "Hóa đơn này không gắn với đơn đặt hàng nào."}
        issues = [ln for ln in invoice.match["lines"] if ln["issues"]]
        return {
            "summary": (
                f"Đối chiếu với {invoice.match['po_no']}: {len(issues)} dòng lệch, "
                f"nguy cơ trả dư {invoice.match['overcharge']} {invoice.currency or ''}."
            ),
            "flags": invoice.match["flags"],
            "lines": issues,
        }


class ListIn(BaseModel):
    limit: int = Field(default=20, ge=1, le=100)


class ListNeedingReview(Tool):
    name: ClassVar[str] = "list_invoices_needing_review"
    description: ClassVar[str] = "Danh sách hóa đơn đang chờ kế toán kiểm tra."
    InputModel: ClassVar[type[BaseModel]] = ListIn
    risk = "read"
    permission: ClassVar[str] = "invoice:review"

    async def resource(self, ctx: ToolContext, args: BaseModel) -> Resource | None:
        return await _accounting("invoices")

    async def run(self, ctx: ToolContext, args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, ListIn)
        async with get_sessionmaker()() as session:
            rows = (
                await session.scalars(
                    select(Invoice)
                    .where(Invoice.status.in_(service.REVIEWABLE))
                    .order_by(Invoice.created_at)
                    .limit(args.limit)
                )
            ).all()
        return {
            "invoices": [
                {
                    "invoice_id": str(i.id),
                    "status": i.status,
                    "invoice_no": i.invoice_no,
                    "flags": i.validation.get("flags", []),
                }
                for i in rows
            ]
        }


class DecideIn(BaseModel):
    invoice_id: uuid.UUID
    fields_hash: str = Field(
        pattern=r"^[0-9a-f]{64}$", description="fields_hash shown on the invoice detail"
    )
    reason: str = Field(default="", max_length=200)
    override: bool = Field(
        default=False,
        description="Manager only: accept price/quantity differences against the order",
    )


class _Decide(Tool):
    InputModel: ClassVar[type[BaseModel]] = DecideIn
    risk = "write"
    permission: ClassVar[str] = "invoice:review"
    approve: ClassVar[bool]

    async def resource(self, ctx: ToolContext, args: BaseModel) -> Resource | None:
        assert isinstance(args, DecideIn)
        # No owner: uploading an invoice must never grant the right to approve it.
        return await _accounting("invoice", None, args.invoice_id)

    async def prepare(self, ctx: ToolContext, args: BaseModel) -> str:
        assert isinstance(args, DecideIn)
        invoice = await _invoice(args.invoice_id)
        if invoice.status not in service.REVIEWABLE:
            raise ToolInputError("Hóa đơn không ở trạng thái chờ duyệt.")
        if service.fields_hash(invoice.extracted, invoice.match) != args.fields_hash:
            raise ToolInputError("Hóa đơn đã thay đổi; hãy mở lại chi tiết trước khi quyết định.")
        if invoice.uploader_id == ctx.user.id:
            raise ToolInputError("Không thể tự duyệt hóa đơn mình tải lên.")
        flags = invoice.validation.get("flags", [])
        await self._check_override(ctx, args)
        blocking = service.blocking_flags(flags, args.override)
        if self.approve and blocking:
            raise ToolInputError("Còn lỗi phải sửa trước khi duyệt: " + ", ".join(blocking))
        verb = "Duyệt" if self.approve else "Từ chối"
        return (
            f"{verb} hóa đơn số {invoice.invoice_no or '?'} "
            f"({invoice.total_amount or '?'} {invoice.currency or ''}); "
            f"cảnh báo: {', '.join(flags) or 'không'}."
            + (f" Chấp nhận ngoại lệ, lý do: {args.reason.strip()}." if args.override else "")
        )

    async def _check_override(self, ctx: ToolContext, args: DecideIn) -> None:
        if not args.override:
            return
        scope = await _accounting("invoice", None, args.invoice_id)
        if not authorize(ctx.user, "match:override", scope).allow:
            raise ToolInputError("Chỉ quản lý kế toán được chấp nhận chênh lệch với đơn hàng.")
        if len(args.reason.strip()) < 10:
            raise ToolInputError("Hãy ghi lý do chấp nhận chênh lệch (ít nhất 10 ký tự).")

    async def run(self, ctx: ToolContext, args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, DecideIn)
        await self._check_override(ctx, args)
        try:
            invoice = await service.decide(
                args.invoice_id,
                ctx.user.id,
                approve=self.approve,
                expected_hash=args.fields_hash,
                reason=args.reason,
                override=args.override,
            )
        except service.InvoiceError as exc:
            raise ToolInputError(str(exc)) from exc
        return {"summary": f"Hóa đơn đã chuyển sang {invoice.status}.", "status": invoice.status}


class ApproveInvoice(_Decide):
    name: ClassVar[str] = "approve_invoice"
    description: ClassVar[str] = "Duyệt hóa đơn đã kiểm tra (cần xác nhận)."
    approve = True


class RejectInvoice(_Decide):
    name: ClassVar[str] = "reject_invoice"
    description: ClassVar[str] = "Từ chối hóa đơn (cần xác nhận)."
    approve = False


class ExportIn(BaseModel):
    invoice_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    format: Literal["csv", "xlsx"] = "csv"


class ExportInvoices(Tool):
    name: ClassVar[str] = "export_invoices"
    description: ClassVar[str] = "Xuất các hóa đơn đã duyệt ra CSV/XLSX (cần xác nhận)."
    InputModel: ClassVar[type[BaseModel]] = ExportIn
    risk = "external"
    permission: ClassVar[str] = "invoice:export"

    async def resource(self, ctx: ToolContext, args: BaseModel) -> Resource | None:
        return await _accounting("invoices")

    async def prepare(self, ctx: ToolContext, args: BaseModel) -> str:
        assert isinstance(args, ExportIn)
        scope = (
            f"{len(args.invoice_ids)} hóa đơn"
            if args.invoice_ids
            else "tất cả hóa đơn đã duyệt chưa xuất"
        )
        return f"Xuất {scope} ra file {args.format.upper()}."

    async def run(self, ctx: ToolContext, args: BaseModel) -> dict[str, Any]:
        assert isinstance(args, ExportIn)
        try:
            result = await service.export(args.invoice_ids or None, ctx.user.id, args.format)
        except service.InvoiceError as exc:
            raise ToolInputError(str(exc)) from exc
        return {"summary": f"Đã xuất {result['count']} hóa đơn.", **result}


def register() -> None:
    for tool in (
        UploadInvoice(),
        GetInvoiceStatus(),
        CheckInvoiceMatch(),
        ListNeedingReview(),
        ApproveInvoice(),
        RejectInvoice(),
        ExportInvoices(),
    ):
        registry.register(tool)
