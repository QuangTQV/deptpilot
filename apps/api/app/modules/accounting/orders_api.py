"""Purchase order endpoints. Accounting creates orders; the ordering department confirms what
arrived. Reading is open to both, and to nobody else."""

import uuid
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.auth.deps import CurrentUser, enforce
from app.core import pagination
from app.core.errors import AppError
from app.db.models import Department
from app.db.session import get_sessionmaker
from app.modules.accounting import procurement, service
from app.modules.accounting.models import PurchaseOrder
from app.rbac.policy import Principal, Resource, authorize

router = APIRouter(prefix="/orders")

Quantity = Annotated[Decimal, Field(gt=0, max_digits=15, decimal_places=3)]


def _error(exc: procurement.OrderError) -> AppError:
    return AppError(exc.code, str(exc), 404 if exc.code == "not_found" else 409)


def _summary(po: PurchaseOrder) -> dict[str, Any]:
    return {
        "id": str(po.id),
        "po_no": po.po_no,
        "department_id": str(po.department_id),
        "vendor_name": po.vendor_name,
        "vendor_tax_code": po.vendor_tax_code,
        "currency": po.currency,
        "created_at": po.created_at.isoformat(),
    }


async def _accounting_scope() -> Resource:
    return Resource("purchase_order", department_id=await service.accounting_department_id())


async def _load(po_id: uuid.UUID, user: Principal) -> PurchaseOrder:
    async with get_sessionmaker()() as session:
        po = await session.get(PurchaseOrder, po_id)
    if po is None:
        raise AppError("not_found", "Order not found", 404)
    if not authorize(user, "po:manage", await _accounting_scope()).allow:
        await enforce(user, "po:read", Resource("purchase_order", po.department_id, id=str(po_id)))
    return po


@router.get("")
async def list_orders(
    user: CurrentUser,
    before: Annotated[str | None, Query(max_length=80)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    query = pagination.apply(
        select(PurchaseOrder), PurchaseOrder.created_at, PurchaseOrder.id, before, limit
    )
    if not authorize(user, "po:manage", await _accounting_scope()).allow:
        await enforce(user, "po:read", Resource("purchase_orders", user.department_id))
        query = query.where(PurchaseOrder.department_id == user.department_id)
    async with get_sessionmaker()() as session:
        rows = (await session.scalars(query)).all()
    return {
        "items": [_summary(po) for po in rows],
        "next_cursor": pagination.encode(rows[-1].created_at, rows[-1].id)
        if len(rows) == limit
        else None,
    }


class LineIn(BaseModel):
    description: str = Field(min_length=1, max_length=500)
    quantity: Quantity
    unit_price: Decimal = Field(ge=0, max_digits=18, decimal_places=2)
    vat_rate: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)


class OrderIn(BaseModel):
    po_no: str = Field(min_length=1, max_length=64)
    department: str = Field(min_length=1, max_length=64, description="Department that ordered")
    vendor_name: str = Field(min_length=1, max_length=255)
    vendor_tax_code: str = Field(pattern=r"^\d{10}(-\d{3})?$")
    currency: str = Field(default="VND", pattern=r"^[A-Z]{3}$")
    lines: list[LineIn] = Field(min_length=1, max_length=200)


@router.post("", status_code=201)
async def create(body: OrderIn, user: CurrentUser) -> dict[str, Any]:
    await enforce(user, "po:manage", await _accounting_scope())
    async with get_sessionmaker()() as session:
        dept = await session.scalar(select(Department.id).where(Department.name == body.department))
    if dept is None:
        raise AppError("invalid", "Unknown department", 422)
    try:
        po = await procurement.create_order(
            actor_id=user.id,
            department_id=dept,
            po_no=body.po_no,
            vendor_name=body.vendor_name,
            vendor_tax_code=body.vendor_tax_code,
            currency=body.currency,
            lines=[procurement.NewLine(**ln.model_dump()) for ln in body.lines],
        )
    except procurement.OrderError as exc:
        raise _error(exc) from exc
    await service.rematch_order(po)  # invoices may have arrived before the order was entered
    return _summary(po)


@router.get("/{po_id}")
async def detail(po_id: uuid.UUID, user: CurrentUser) -> dict[str, Any]:
    po = await _load(po_id, user)
    async with get_sessionmaker()() as session:
        lines = await procurement.order_lines(session, po_id)
    receive_scope = Resource("purchase_order", po.department_id, id=str(po_id))
    return {
        **_summary(po),
        "can_receive": po.created_by != user.id
        and authorize(user, "receipt:create", receive_scope).allow,
        "lines": [
            {
                "id": ln.id,
                "description": ln.description,
                "quantity": str(ln.quantity),
                "unit_price": str(ln.unit_price),
                "vat_rate": str(ln.vat_rate) if ln.vat_rate is not None else None,
                "received": str(ln.received),
                "billed": str(ln.billed),
            }
            for ln in lines
        ],
    }


class ReceiptLineIn(BaseModel):
    po_line_id: uuid.UUID
    quantity: Quantity


class ReceiptIn(BaseModel):
    lines: list[ReceiptLineIn] = Field(min_length=1, max_length=200)
    note: str = Field(default="", max_length=255)


@router.post("/{po_id}/receipts", status_code=201)
async def receive(po_id: uuid.UUID, body: ReceiptIn, user: CurrentUser) -> dict[str, Any]:
    po = await _load(po_id, user)
    await enforce(
        user, "receipt:create", Resource("purchase_order", po.department_id, id=str(po_id))
    )
    quantities = {ln.po_line_id: ln.quantity for ln in body.lines}
    if len(quantities) != len(body.lines):
        raise AppError("invalid", "Each order line may appear once per receipt", 422)
    try:
        receipt = await procurement.record_receipt(po_id, user.id, quantities, body.note)
    except procurement.OrderError as exc:
        raise _error(exc) from exc
    return {"id": str(receipt.id), "invoices_refreshed": await service.rematch_order(po)}
