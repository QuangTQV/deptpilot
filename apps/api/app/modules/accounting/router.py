"""Accounting HTTP API: upload, scoped lists, review edits, decisions and exports.

Approve/reject/export go through the same tools as chat, so they create an approval that
the reviewer confirms at ``/approvals/{id}/approve`` (hash-bound, spec 4.5).
"""

import re
import uuid
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.auth.deps import CurrentUser, enforce, require
from app.core import audit, pagination
from app.core.errors import AppError
from app.core.storage import get_store
from app.db.session import get_sessionmaker
from app.modules.accounting import orders_api, service
from app.modules.accounting.models import ExpenseLimit, Invoice
from app.rbac.policy import Principal, Resource, authorize
from app.tools.base import ToolContext
from app.tools.registry import registry
from app.tools.runner import ToolRunner

router = APIRouter(prefix="/accounting", tags=["accounting"])
router.include_router(orders_api.router)
_EXPORT_KEY = re.compile(r"^exports/[0-9a-f]{32}\.(csv|xlsx)$")


def _error(exc: service.InvoiceError) -> AppError:
    status = {"not_found": 404, "too_large": 413, "unsupported_type": 415}.get(exc.code, 409)
    return AppError(exc.code, str(exc), status)


def _summary(i: Invoice) -> dict[str, Any]:
    return {
        "id": str(i.id),
        "status": i.status,
        "file_name": i.file_name,
        "invoice_no": i.invoice_no,
        "issue_date": i.issue_date.isoformat() if i.issue_date else None,
        "total_amount": str(i.total_amount) if i.total_amount is not None else None,
        "currency": i.currency,
        "flags": i.validation.get("flags", []),
    }


@router.post("/invoices", status_code=202)
async def upload(
    user: Annotated[Principal, Depends(require("invoice:upload"))],
    file: Annotated[UploadFile, File()],
) -> dict[str, str]:
    """A direct upload by the signed-in user (chat uploads confirm through a tool)."""
    data = await file.read(10 * 1024 * 1024 + 1)
    name = file.filename or "invoice.pdf"
    try:
        key = service.stage(name, data)
    except service.InvoiceError as exc:
        raise _error(exc) from exc
    invoice = await service.create(user.id, user.department_id, name, key)
    return {"id": str(invoice.id), "status": invoice.status}


@router.get("/invoices")
async def list_invoices(
    user: CurrentUser,
    status: Annotated[str | None, Query(max_length=16)] = None,
    before: Annotated[str | None, Query(max_length=80, description="Keyset cursor")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    """Accounting reviewers see every invoice; everyone else only their own uploads."""
    scope = Resource("invoices", department_id=await service.accounting_department_id())
    query = pagination.apply(select(Invoice), Invoice.created_at, Invoice.id, before, limit)
    if not authorize(user, "invoice:review", scope).allow:
        await enforce(user, "invoice:read")
        query = query.where(Invoice.uploader_id == user.id)
    if status:
        query = query.where(Invoice.status == status)
    async with get_sessionmaker()() as session:
        rows = (await session.scalars(query)).all()
    return {
        "items": [_summary(i) for i in rows],
        "next_cursor": pagination.encode(rows[-1].created_at, rows[-1].id)
        if len(rows) == limit
        else None,
    }


async def _load_scoped(
    invoice_id: uuid.UUID, user: Principal, permission: str, owner_counts: bool = True
) -> Invoice:
    async with get_sessionmaker()() as session:
        invoice = await session.get(Invoice, invoice_id)
    if invoice is None:
        raise AppError("not_found", "Invoice not found", 404)
    await enforce(
        user,
        permission,
        Resource(
            "invoice",
            department_id=await service.accounting_department_id(),
            owner_id=invoice.uploader_id if owner_counts else None,
            id=str(invoice_id),
        ),
    )
    return invoice


_MEDIA = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


@router.get("/invoices/{invoice_id}/file")
async def invoice_file(invoice_id: uuid.UUID, user: CurrentUser) -> Response:
    """The uploaded file, for side-by-side review. Same scope as the invoice itself."""
    invoice = await _load_scoped(invoice_id, user, "invoice:read")
    suffix = "." + invoice.file_name.rsplit(".", 1)[-1].lower() if "." in invoice.file_name else ""
    data = get_store().get(invoice.file_key)
    await audit.record(
        "invoice.file_read",
        actor_id=user.id,
        resource_type="invoice",
        resource_id=str(invoice_id),
        decision="allow",
    )
    return Response(
        data,
        media_type=_MEDIA.get(suffix, "application/octet-stream"),
        headers={
            "Content-Disposition": "inline",
            "X-Content-Type-Options": "nosniff",
            # No scripts or network from the file itself; object-src 'self' lets the browser's PDF
            # viewer render it (default-src 'none' alone blanks the viewer), and only our own
            # pages may frame it.
            "Content-Security-Policy": (
                "default-src 'none'; object-src 'self'; style-src 'unsafe-inline'; "
                "frame-ancestors 'self'"
            ),
        },
    )


@router.get("/invoices/{invoice_id}")
async def detail(invoice_id: uuid.UUID, user: CurrentUser) -> dict[str, Any]:
    invoice = await _load_scoped(invoice_id, user, "invoice:read")
    return {
        **_summary(invoice),
        "source_type": invoice.source_type,
        "extracted": invoice.extracted,
        "confidence": invoice.confidence,
        "fields_hash": service.fields_hash(invoice.extracted, invoice.match),
        "match": invoice.match or None,
        "error": invoice.error,
    }


class LinkIn(BaseModel):
    po_id: uuid.UUID | None


@router.put("/invoices/{invoice_id}/order")
async def link_order(invoice_id: uuid.UUID, body: LinkIn, user: CurrentUser) -> dict[str, Any]:
    await _load_scoped(invoice_id, user, "invoice:review", owner_counts=False)
    try:
        return {"flags": await service.link_order(invoice_id, user.id, body.po_id)}
    except service.InvoiceError as exc:
        raise _error(exc) from exc


class ConfirmItemIn(BaseModel):
    line: int = Field(ge=0, le=500)
    po_line_id: uuid.UUID


@router.post("/invoices/{invoice_id}/items")
async def confirm_item(
    invoice_id: uuid.UUID, body: ConfirmItemIn, user: CurrentUser
) -> dict[str, Any]:
    await _load_scoped(invoice_id, user, "invoice:review", owner_counts=False)
    try:
        flags = await service.confirm_item(invoice_id, user.id, body.line, body.po_line_id)
    except service.InvoiceError as exc:
        raise _error(exc) from exc
    return {"flags": flags}


class EditIn(BaseModel):
    fields: dict[str, Any] = Field(min_length=1, max_length=20)


@router.patch("/invoices/{invoice_id}")
async def edit(invoice_id: uuid.UUID, body: EditIn, user: CurrentUser) -> dict[str, Any]:
    await _load_scoped(invoice_id, user, "invoice:review", owner_counts=False)
    try:
        flags = await service.edit(invoice_id, user.id, body.fields)
    except service.InvoiceError as exc:
        raise _error(exc) from exc
    return {"flags": flags}


async def _tool(user: Principal, name: str, args: dict[str, Any]) -> dict[str, Any]:
    result = await ToolRunner(registry).execute(ToolContext(user), name, args)
    if result.status == "denied":
        raise AppError("forbidden", "Not allowed", 403)
    if result.status == "error":
        raise AppError("invalid", str(result.data.get("error", "invalid")), 409)
    return {
        "status": result.status,
        "approval_id": str(result.approval_id),
        "summary": result.data.get("summary"),
    }


class DecisionIn(BaseModel):
    fields_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason: str = Field(default="", max_length=200)
    override: bool = False


@router.post("/invoices/{invoice_id}/approve")
async def approve(invoice_id: uuid.UUID, body: DecisionIn, user: CurrentUser) -> dict[str, Any]:
    return await _tool(
        user, "approve_invoice", {"invoice_id": str(invoice_id), **body.model_dump()}
    )


@router.post("/invoices/{invoice_id}/reject")
async def reject(invoice_id: uuid.UUID, body: DecisionIn, user: CurrentUser) -> dict[str, Any]:
    return await _tool(user, "reject_invoice", {"invoice_id": str(invoice_id), **body.model_dump()})


class ExportIn(BaseModel):
    invoice_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    format: Literal["csv", "xlsx"] = "csv"


@router.post("/exports")
async def request_export(body: ExportIn, user: CurrentUser) -> dict[str, Any]:
    return await _tool(user, "export_invoices", body.model_dump(mode="json"))


@router.get("/exports/{name}")
async def download(
    name: str, user: Annotated[Principal, Depends(require("invoice:export"))]
) -> Response:
    key = f"exports/{name}"
    if not _EXPORT_KEY.match(key):
        raise AppError("not_found", "Export not found", 404)
    await enforce(
        user,
        "invoice:export",
        Resource("export", department_id=await service.accounting_department_id()),
    )
    try:
        data = get_store().get(key)
    except Exception as exc:
        raise AppError("not_found", "Export not found", 404) from exc
    await audit.record(
        "export.download",
        actor_id=user.id,
        resource_type="export",
        resource_id=key,
        decision="allow",
        details={},
    )
    media = (
        "text/csv"
        if key.endswith(".csv")
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    return Response(
        data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )


class LimitIn(BaseModel):
    department_id: uuid.UUID
    max_amount_per_invoice: Decimal = Field(gt=0, max_digits=18, decimal_places=2)


@router.put("/limits")
async def set_limit(body: LimitIn, user: CurrentUser) -> dict[str, str]:
    await enforce(
        user,
        "limits:manage",
        Resource("expense_limit", department_id=await service.accounting_department_id()),
    )
    async with get_sessionmaker()() as session, session.begin():
        limit = await session.scalar(
            select(ExpenseLimit).where(
                ExpenseLimit.department_id == body.department_id, ExpenseLimit.category.is_(None)
            )
        )
        if limit is None:
            session.add(
                ExpenseLimit(
                    department_id=body.department_id,
                    max_amount_per_invoice=body.max_amount_per_invoice,
                )
            )
        else:
            limit.max_amount_per_invoice = body.max_amount_per_invoice
    await audit.record(
        "limit.set",
        actor_id=user.id,
        resource_type="department",
        resource_id=str(body.department_id),
        decision="allow",
        details={"max": str(body.max_amount_per_invoice)},
    )
    return {"status": "ok"}
