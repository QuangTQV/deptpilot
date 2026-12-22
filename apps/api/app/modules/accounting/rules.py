"""Deterministic invoice validation (spec 6.2). Each finding is a stable flag code."""

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

CONFIG = Path(__file__).resolve().parents[3] / "config" / "accounting.yaml"
_TAX_CODE = re.compile(r"^\d{10}$|^\d{10}-\d{3}$")

MISSING_REQUIRED_FIELD = "MISSING_REQUIRED_FIELD"
LINE_SUM_MISMATCH = "LINE_SUM_MISMATCH"
TOTAL_MISMATCH = "TOTAL_MISMATCH"
VAT_RATE_INVALID = "VAT_RATE_INVALID"
TAX_CODE_FORMAT = "TAX_CODE_FORMAT"
DATE_IN_FUTURE = "DATE_IN_FUTURE"
DATE_TOO_OLD = "DATE_TOO_OLD"
DUPLICATE_INVOICE = "DUPLICATE_INVOICE"
OVER_LIMIT = "OVER_LIMIT"
LOW_CONFIDENCE = "LOW_CONFIDENCE"


@lru_cache
def config() -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load(CONFIG.read_text())
    return raw


@dataclass
class Line:
    description: str
    quantity: Decimal | None
    unit_price: Decimal | None
    amount: Decimal | None
    vat_rate: Decimal | None


@dataclass
class NormalisedInvoice:
    invoice_no: str | None = None
    invoice_series: str | None = None
    issue_date: date | None = None
    po_no: str | None = None
    seller_name: str | None = None
    seller_tax_code: str | None = None
    buyer_name: str | None = None
    buyer_tax_code: str | None = None
    currency: str | None = "VND"
    subtotal: Decimal | None = None
    vat_amount: Decimal | None = None
    total_amount: Decimal | None = None
    lines: list[Line] = field(default_factory=list)
    confidence: dict[str, float] = field(default_factory=dict)


def dedupe_key(inv: NormalisedInvoice) -> str | None:
    parts = [
        inv.seller_tax_code,
        inv.invoice_series,
        inv.invoice_no,
        inv.issue_date,
        inv.total_amount,
    ]
    if inv.seller_tax_code is None or inv.invoice_no is None:
        return None
    total = f"{inv.total_amount:.2f}" if inv.total_amount is not None else ""
    raw = "|".join(["" if p is None else str(p) for p in parts[:4]] + [total])
    return hashlib.sha256(raw.encode()).hexdigest()


def validate(
    inv: NormalisedInvoice,
    *,
    today: date,
    duplicate: bool = False,
    limit: Decimal | None = None,
) -> list[str]:
    cfg = config()
    tolerance = Decimal(str(cfg["amount_tolerance"]))
    flags: list[str] = []
    missing = [f for f in cfg["required_fields"] if getattr(inv, f) in (None, "")]
    if missing:
        flags.append(MISSING_REQUIRED_FIELD)
    amounts = [ln.amount for ln in inv.lines]
    if inv.subtotal is not None and amounts and all(a is not None for a in amounts):
        if abs(sum(a for a in amounts if a is not None) - inv.subtotal) > tolerance:
            flags.append(LINE_SUM_MISMATCH)
    if None not in (inv.subtotal, inv.vat_amount, inv.total_amount):
        assert inv.subtotal is not None and inv.vat_amount is not None
        assert inv.total_amount is not None
        if abs(inv.subtotal + inv.vat_amount - inv.total_amount) > tolerance:
            flags.append(TOTAL_MISMATCH)
    allowed = {Decimal(str(r)) for r in cfg["vat_rates"]}
    if any(ln.vat_rate is not None and ln.vat_rate not in allowed for ln in inv.lines):
        flags.append(VAT_RATE_INVALID)
    codes = [c for c in (inv.seller_tax_code, inv.buyer_tax_code) if c]
    if any(not _TAX_CODE.match(c) for c in codes):
        flags.append(TAX_CODE_FORMAT)
    if inv.issue_date is not None:
        if inv.issue_date > today:
            flags.append(DATE_IN_FUTURE)
        elif inv.issue_date < today - timedelta(days=int(cfg["max_age_days"])):
            flags.append(DATE_TOO_OLD)
    if duplicate:
        flags.append(DUPLICATE_INVOICE)
    if limit is not None and inv.total_amount is not None and inv.total_amount > limit:
        flags.append(OVER_LIMIT)
    threshold = float(cfg["confidence_threshold"])
    for name in cfg["required_fields"]:
        if getattr(inv, name) not in (None, "") and inv.confidence.get(name, 0.0) < threshold:
            flags.append(f"{LOW_CONFIDENCE}:{name}")
    return flags
