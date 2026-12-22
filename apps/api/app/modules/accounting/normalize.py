"""Normalisation (spec 6.1 step 5): Unicode NFC, dates, Vietnamese number formats.

Number rules, in order:
- both "." and "," present: the one that appears last is the decimal separator
  (``1.234.567,89`` and ``1,234,567.89``);
- one kind repeated (``1.234.567``) or followed by exactly three digits in VND
  (``12.500``): thousands separator;
- otherwise a single separator followed by 1–2 digits is a decimal mark.
VND has no minor unit in practice, so ``12.500`` in VND is twelve thousand five hundred.
"""

import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation

_NUMBER = re.compile(r"-?[\d.,\s]*\d")
_DATE = re.compile(r"(\d{1,2})\s*[/.\-]\s*(\d{1,2})\s*[/.\-]\s*(\d{4})")
_DATE_WORDS = re.compile(r"(?:ngày\s*)?(\d{1,2})\s*tháng\s*(\d{1,2})\s*năm\s*(\d{4})", re.I)


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def parse_amount(raw: object, currency: str | None = "VND") -> Decimal | None:
    if raw is None:
        return None
    if isinstance(raw, int | float | Decimal):
        return Decimal(str(raw))
    match = _NUMBER.search(str(raw))
    if not match:
        return None
    text = re.sub(r"\s", "", match.group())
    negative = text.startswith("-")
    text = text.lstrip("-")
    has_dot, has_comma = "." in text, "," in text
    if has_dot and has_comma:
        decimal_sep = "," if text.rfind(",") > text.rfind(".") else "."
        thousands = "." if decimal_sep == "," else ","
        text = text.replace(thousands, "").replace(decimal_sep, ".")
    elif has_dot or has_comma:
        sep = "." if has_dot else ","
        parts = text.split(sep)
        thousands_like = all(len(p) == 3 for p in parts[1:])
        if len(parts) > 2 or (thousands_like and (currency or "VND").upper() == "VND"):
            text = text.replace(sep, "")
        elif len(parts[-1]) in (1, 2):
            text = text.replace(sep, ".")
        else:
            text = text.replace(sep, "")
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return -value if negative else value


def parse_date(raw: object) -> date | None:
    if raw is None:
        return None
    if isinstance(raw, date):
        return raw
    text = nfc(str(raw))
    try:
        return date.fromisoformat(text.strip()[:10])
    except ValueError:
        pass
    match = _DATE.search(text) or _DATE_WORDS.search(text)
    if not match:
        return None
    day, month, year = (int(g) for g in match.groups())
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_rate(raw: object) -> Decimal | None:
    value = parse_amount(raw, currency="pct")
    if value is None:
        return None
    return value * 100 if Decimal(0) < value < 1 else value


_DASHES = re.compile("[\u00ad\u2010-\u2015\u2212]")


def tax_code(raw: object) -> str | None:
    if raw is None:
        return None
    text = _DASHES.sub("-", nfc(str(raw)))
    return re.sub(r"[^\d\-]", "", text) or None


def po_number(raw: object) -> str | None:
    """``po 2026‑014`` and ``PO-2026-014`` are the same order: upper case, single dashes."""
    if raw is None:
        return None
    text = _DASHES.sub("-", nfc(str(raw))).upper()
    return "-".join(re.findall(r"[A-Z0-9/]+", text))[:64] or None
