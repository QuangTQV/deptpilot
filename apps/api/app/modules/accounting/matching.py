"""Three-way matching: invoice lines against the purchase order and what was received.

Pure functions, no database and no model (ADR-0014). Item names on an invoice rarely equal the
names on the order, so lines are paired by a text score; every amount is then compared by code.

Pairing rules, in order:
- a name a reviewer already confirmed for this vendor (an alias) always wins;
- specification tokens (``A4``, ``70gsm``, ``107A``) of the same shape but different value mean a
  different product, however similar the rest of the name is;
- an equal unit price adds a little to a plausible text match, never enough to create one;
- two candidates that score almost the same are reported as ambiguous, not guessed.
"""

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from app.rag.embeddings import fold

PO_NOT_FOUND = "PO_NOT_FOUND"
PO_VENDOR_MISMATCH = "PO_VENDOR_MISMATCH"
PO_CURRENCY_MISMATCH = "PO_CURRENCY_MISMATCH"
PO_ITEM_UNMATCHED = "PO_ITEM_UNMATCHED"
PO_ITEM_AMBIGUOUS = "PO_ITEM_AMBIGUOUS"
PO_LINE_INCOMPLETE = "PO_LINE_INCOMPLETE"
PO_PRICE_OVER = "PO_PRICE_OVER"
PO_QTY_OVER_RECEIVED = "PO_QTY_OVER_RECEIVED"
PO_VAT_MISMATCH = "PO_VAT_MISMATCH"

# Commercial exceptions a manager may accept with a reason. The others mean the pairing itself is
# unknown, so there is nothing to accept yet: link the order or confirm the item first.
OVERRIDABLE = (PO_ITEM_UNMATCHED, PO_PRICE_OVER, PO_QTY_OVER_RECEIVED, PO_VAT_MISMATCH)

_UNIT = r"(gsm|g|kg|ml|l|mm|cm|m|gb|tb|inch|w|v|mah)"
_NUM_UNIT = re.compile(rf"(\d+(?:[.,]\d+)?)\s+{_UNIT}\b")
_TOKEN = re.compile(r"\d+[.,]\d+[a-z]*|[a-z0-9]+")


@dataclass(frozen=True)
class MatchConfig:
    min_score: float = 0.5
    ambiguity_margin: float = 0.05
    price_bonus: float = 0.12
    price_tolerance_pct: Decimal = Decimal("0.5")
    abbreviations: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class OrderLine:
    id: str
    description: str
    quantity: Decimal
    unit_price: Decimal
    vat_rate: Decimal | None = None
    received: Decimal = Decimal(0)
    billed: Decimal = Decimal(0)  # on other approved invoices


@dataclass(frozen=True)
class BilledLine:
    description: str
    quantity: Decimal | None
    unit_price: Decimal | None
    vat_rate: Decimal | None = None


@dataclass
class LineMatch:
    index: int
    order_line_id: str | None
    score: float
    source: str  # alias | text | none
    issues: list[str] = field(default_factory=list)
    candidates: list[str] = field(default_factory=list)  # order line ids, when ambiguous
    overcharge: Decimal = Decimal(0)


@dataclass
class MatchResult:
    lines: list[LineMatch]
    flags: list[str]
    overcharge: Decimal


def item_key(description: str) -> str:
    """Accent-, case- and punctuation-insensitive form of an item name (alias lookup key)."""
    return " ".join(_TOKEN.findall(fold(description)))


def tokens(description: str, abbreviations: Mapping[str, str] | None = None) -> list[str]:
    text = _NUM_UNIT.sub(r"\1\2", fold(description))
    out: list[str] = []
    for token in _TOKEN.findall(text):
        out += (abbreviations or {}).get(token, token).replace(",", ".").split()
    return out


def _shape(token: str) -> str | None:
    """``a4`` → ``a#``, ``70gsm`` → ``#gsm``. Plain numbers and words have no shape."""
    if token.replace(".", "").isdigit() or not any(c.isdigit() for c in token):
        return None
    return re.sub(r"\d+(?:\.\d+)?", "#", token)


def specs_conflict(a: Sequence[str], b: Sequence[str]) -> bool:
    def by_shape(items: Sequence[str]) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for item in items:
            shape = _shape(item)
            if shape:
                out.setdefault(shape, set()).add(item)
        return out

    left, right = by_shape(a), by_shape(b)
    return any(left[s].isdisjoint(right[s]) for s in left.keys() & right.keys())


def _dice(a: Counter[str], b: Counter[str]) -> float:
    total = sum(a.values()) + sum(b.values())
    return 2 * sum((a & b).values()) / total if total else 0.0


def _trigrams(items: Sequence[str]) -> Counter[str]:
    text = f"  {' '.join(items)} "
    return Counter(text[i : i + 3] for i in range(len(text) - 2))


def text_score(a: str, b: str, abbreviations: Mapping[str, str] | None = None) -> float:
    """0..1. Half shared words relative to the shorter name (suppliers add or drop words),
    half character trigrams (typos and OCR damage)."""
    ta, tb = tokens(a, abbreviations), tokens(b, abbreviations)
    if not ta or not tb or specs_conflict(ta, tb):
        return 0.0
    ca, cb = Counter(ta), Counter(tb)
    overlap = sum((ca & cb).values()) / min(len(ta), len(tb))
    if min(len(ta), len(tb)) == 1:  # one shared generic word is weak evidence
        overlap *= 0.6
    return 0.5 * overlap + 0.5 * _dice(_trigrams(ta), _trigrams(tb))


def _within(price: Decimal, reference: Decimal, pct: Decimal) -> bool:
    return abs(price - reference) <= reference * pct / 100


def pair(
    lines: Sequence[BilledLine],
    order: Sequence[OrderLine],
    aliases: Mapping[str, str],
    cfg: MatchConfig,
) -> list[LineMatch]:
    """Pair each invoice line with an order line. ``aliases``: item_key on invoices → item_key on
    orders, already limited to this vendor."""
    result = [LineMatch(i, None, 0.0, "none") for i in range(len(lines))]
    scores: list[list[tuple[float, str]]] = []
    for i, line in enumerate(lines):
        target = aliases.get(item_key(line.description))
        known = next((o for o in order if target and item_key(o.description) == target), None)
        if known is not None:
            result[i] = LineMatch(i, known.id, 1.0, "alias")
            scores.append([])
            continue
        row = []
        for o in order:
            score = text_score(line.description, o.description, cfg.abbreviations)
            if score >= 0.25 and line.unit_price is not None:
                if _within(line.unit_price, o.unit_price, cfg.price_tolerance_pct):
                    score = min(1.0, score + cfg.price_bonus)
            row.append((round(score, 4), o.id))
        scores.append(sorted(row, key=lambda s: -s[0]))

    # Best pairs first, one order line each; a line left over may then share an order line
    # (suppliers split one ordered item over two invoice lines).
    taken = {m.order_line_id for m in result if m.order_line_id}
    ranked = sorted(
        ((s, i, oid) for i, row in enumerate(scores) for s, oid in row if s >= cfg.min_score),
        key=lambda t: (-t[0], t[1]),
    )
    for exclusive in (True, False):
        for score, i, oid in ranked:
            if result[i].order_line_id or (exclusive and oid in taken):
                continue
            result[i] = LineMatch(i, oid, score, "text")
            taken.add(oid)

    for i, row in enumerate(scores):
        chosen = result[i]
        if chosen.source != "text":
            continue
        close = [oid for s, oid in row if s >= max(cfg.min_score, row[0][0] - cfg.ambiguity_margin)]
        # Also ambiguous when the best candidate went to another line and this took second best.
        if len(close) > 1 or chosen.order_line_id != row[0][1]:
            chosen.candidates = list(dict.fromkeys([*close, chosen.order_line_id or ""]))
    return result


def match(
    lines: Sequence[BilledLine],
    order: Sequence[OrderLine],
    *,
    aliases: Mapping[str, str] | None = None,
    cfg: MatchConfig | None = None,
) -> MatchResult:
    cfg = cfg or MatchConfig()
    paired = pair(lines, order, aliases or {}, cfg)
    by_id = {o.id: o for o in order}
    used: dict[str, Decimal] = {}
    for m in paired:
        line = lines[m.index]
        if m.candidates:
            m.issues.append(PO_ITEM_AMBIGUOUS)
        if m.order_line_id is None:
            m.issues.append(PO_ITEM_UNMATCHED)
            if line.quantity is not None and line.unit_price is not None:
                m.overcharge = line.quantity * line.unit_price
            continue
        ordered = by_id[m.order_line_id]
        if line.quantity is None or line.unit_price is None:
            m.issues.append(PO_LINE_INCOMPLETE)  # nothing to compare: never pass silently
            continue
        before = used.get(ordered.id, ordered.billed)
        used[ordered.id] = before + line.quantity
        excess = min(line.quantity, max(Decimal(0), before + line.quantity - ordered.received))
        if excess > 0:
            m.issues.append(PO_QTY_OVER_RECEIVED)
            m.overcharge += excess * line.unit_price
        if line.unit_price > ordered.unit_price * (1 + cfg.price_tolerance_pct / 100):
            m.issues.append(PO_PRICE_OVER)
            m.overcharge += (line.quantity - excess) * (line.unit_price - ordered.unit_price)
        if None not in (line.vat_rate, ordered.vat_rate) and line.vat_rate != ordered.vat_rate:
            m.issues.append(PO_VAT_MISMATCH)
    flags = list(dict.fromkeys(issue for m in paired for issue in m.issues))
    return MatchResult(paired, flags, sum((m.overcharge for m in paired), Decimal(0)))
