"""Campaign analytics (spec 7.3): strict CSV schema, fixed formulas, checked narrative.

Every number the user sees is computed here. The model only writes commentary from the
computed JSON, and that commentary is rejected if it contains any number not in the
computed set (within rounding); a template summary is used instead.
"""

import csv
import io
import json
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from app.agent.untrusted import UNTRUSTED_RULE
from app.llm.gateway import LLMGateway
from app.llm.types import Block, ChatRequest, Message

COLUMNS = ["campaign", "channel", "date", "impressions", "clicks", "cost", "conversions", "revenue"]
MAX_ROWS = 5000
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


class CsvError(ValueError):
    def __init__(self, code: str, message: str, row: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.row = row


@dataclass
class Row:
    campaign: str
    channel: str
    date: date
    impressions: int
    clicks: int
    cost: Decimal
    conversions: int
    revenue: Decimal


def parse_csv(data: bytes) -> list[Row]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CsvError("encoding", "File phải là UTF-8.") from exc
    reader = csv.reader(io.StringIO(text))
    header = [h.strip().lower() for h in next(reader, [])]
    if header != COLUMNS:
        raise CsvError("schema", "Cột phải đúng: " + ",".join(COLUMNS))
    rows: list[Row] = []
    for number, cells in enumerate(reader, start=2):
        if not any(c.strip() for c in cells):
            continue
        if len(cells) != len(COLUMNS):
            raise CsvError("schema", f"Dòng {number}: sai số cột.", number)
        if any(c.strip().startswith(FORMULA_START) for c in cells):
            raise CsvError(
                "formula", f"Dòng {number}: ô bắt đầu bằng = + - @ không được nhận.", number
            )
        values = dict(zip(COLUMNS, (c.strip() for c in cells), strict=True))
        try:
            row = Row(
                campaign=values["campaign"][:120],
                channel=values["channel"][:32],
                date=date.fromisoformat(values["date"]),
                impressions=int(values["impressions"]),
                clicks=int(values["clicks"]),
                cost=Decimal(values["cost"]),
                conversions=int(values["conversions"]),
                revenue=Decimal(values["revenue"]),
            )
        except (ValueError, InvalidOperation) as exc:
            raise CsvError("type", f"Dòng {number}: giá trị không hợp lệ.", number) from exc
        if (
            not row.campaign
            or min(row.impressions, row.clicks, row.conversions) < 0
            or row.cost < 0
            or row.revenue < 0
            or row.clicks > row.impressions
        ):
            raise CsvError("range", f"Dòng {number}: số liệu không hợp lệ.", number)
        rows.append(row)
        if len(rows) > MAX_ROWS:
            raise CsvError("too_many_rows", f"Tối đa {MAX_ROWS} dòng.")
    if not rows:
        raise CsvError("empty", "File không có dữ liệu.")
    return rows


def _ratio(a: Decimal | int, b: Decimal | int, places: str = "0.0001") -> Decimal | None:
    if not b:
        return None
    return (Decimal(a) / Decimal(b)).quantize(Decimal(places), ROUND_HALF_UP)


def _metrics(rows: list[Row]) -> dict[str, Any]:
    impressions = sum(r.impressions for r in rows)
    clicks = sum(r.clicks for r in rows)
    cost = sum((r.cost for r in rows), Decimal(0))
    conversions = sum(r.conversions for r in rows)
    revenue = sum((r.revenue for r in rows), Decimal(0))
    return {
        "impressions": impressions,
        "clicks": clicks,
        "cost": cost,
        "conversions": conversions,
        "revenue": revenue,
        "ctr": _ratio(clicks, impressions),
        "cpc": _ratio(cost, clicks, "0.01"),
        "cpa": _ratio(cost, conversions, "0.01"),
        "roas": _ratio(revenue, cost, "0.01"),
    }


@dataclass
class Report:
    period: dict[str, str]
    totals: dict[str, Any]
    previous: dict[str, Any] | None
    change: dict[str, Any]
    campaigns: list[dict[str, Any]] = field(default_factory=list)
    top: list[str] = field(default_factory=list)
    bottom: list[str] = field(default_factory=list)

    def as_json(self) -> dict[str, Any]:
        def plain(value: Any) -> Any:
            if isinstance(value, Decimal):
                return str(value)
            if isinstance(value, dict):
                return {k: plain(v) for k, v in value.items()}
            if isinstance(value, list):
                return [plain(v) for v in value]
            return value

        return plain(vars(self))  # type: ignore[no-any-return]


def analyse(rows: list[Row]) -> Report:
    """Totals and ratios for the latest period; the previous period is the same number of
    days immediately before it (period-over-period change)."""
    end = max(r.date for r in rows)
    start = min(r.date for r in rows)
    span = (end - start).days + 1
    half = span // 2
    current_start = start
    if half >= 1:
        current_start = date.fromordinal(end.toordinal() - half + 1)
    current = [r for r in rows if r.date >= current_start]
    previous = [r for r in rows if r.date < current_start]
    totals = _metrics(current)
    prev = _metrics(previous) if previous else None
    change: dict[str, Any] = {}
    if prev:
        for key in ("impressions", "clicks", "cost", "conversions", "revenue"):
            base = prev[key]
            change[key] = _ratio(Decimal(totals[key]) - Decimal(base), base) if base else None
    by_campaign: dict[str, list[Row]] = {}
    for r in current:
        by_campaign.setdefault(r.campaign, []).append(r)
    campaigns = [{"campaign": name, **_metrics(items)} for name, items in by_campaign.items()]
    ranked = sorted(
        (c for c in campaigns if c["roas"] is not None),
        key=lambda c: (-c["roas"], c["campaign"]),
    )
    return Report(
        period={"from": current_start.isoformat(), "to": end.isoformat()},
        totals=totals,
        previous=prev,
        change=change,
        campaigns=sorted(campaigns, key=lambda c: c["campaign"]),
        top=[c["campaign"] for c in ranked[:3]],
        bottom=[c["campaign"] for c in ranked[-3:][::-1]] if len(ranked) > 3 else [],
    )


# ---------------------------------------------------------------- narrative post-check

_NUM = re.compile(r"\d[\d.,]*\d|\d")


def _variants(value: Decimal) -> set[Decimal]:
    out = set()
    for scale in (Decimal(1), Decimal(100)):  # ratios may be quoted as percentages
        v = value * scale
        for places in ("1", "0.1", "0.01", "0.0001"):
            out.add(v.quantize(Decimal(places), ROUND_HALF_UP))
    return out


def allowed_numbers(report: dict[str, Any]) -> set[Decimal]:
    allowed: set[Decimal] = set()

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)
        elif isinstance(value, str | int | float) and not isinstance(value, bool):
            for match in _NUM.finditer(str(value)):
                try:
                    allowed.update(_variants(Decimal(match.group().replace(",", ""))))
                except InvalidOperation:
                    continue

    walk(report)
    return allowed


def _parse_number(token: str) -> Decimal | None:
    """Narrative numbers may use Vietnamese (1.234,5) or English (1,234.5) separators."""
    if re.fullmatch(r"[1-9]\d{0,2}(\.\d{3})+(,\d+)?", token):
        token = token.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", token):
        token = token.replace(",", "")
    elif "," in token and "." not in token:
        token = token.replace(",", ".")
    try:
        return Decimal(token)
    except InvalidOperation:
        return None


def unsupported_numbers(narrative: str, report: dict[str, Any]) -> list[str]:
    allowed = allowed_numbers(report)
    bad = []
    for match in _NUM.finditer(narrative):
        value = _parse_number(match.group())
        if value is None:
            continue
        if not (_variants(value) & allowed):
            bad.append(match.group())
    return bad


def template_summary(report: dict[str, Any]) -> str:
    t = report["totals"]
    parts = [
        f"Kỳ {report['period']['from']} – {report['period']['to']}: {t['impressions']} lượt "
        f"hiển thị, {t['clicks']} lượt nhấp, chi phí {t['cost']}, doanh thu {t['revenue']}.",
        f"CTR {t['ctr']}, CPC {t['cpc']}, CPA {t['cpa']}, ROAS {t['roas']}.",
    ]
    if report["top"]:
        parts.append("Hiệu quả cao nhất (ROAS): " + ", ".join(report["top"]) + ".")
    return " ".join(parts)


async def narrative(report: dict[str, Any], gateway: LLMGateway) -> tuple[str, str]:
    """Returns (text, source) where source is ``model`` or ``template``."""
    prompt = (
        "Viết 3–4 câu nhận xét tiếng Việt về kết quả chiến dịch từ JSON dưới đây. Chỉ dùng "
        "đúng các con số có trong JSON, không tự tính thêm số mới. "
        f"{UNTRUSTED_RULE}\n\n{json.dumps(report, ensure_ascii=False)}"
    )
    response = await gateway.chat(
        "report_narrative",
        ChatRequest(messages=[Message("user", [Block(type="text", text=prompt)])], temperature=0),
    )
    text = "".join(b.text or "" for b in response.content if b.type == "text").strip()
    if not text or unsupported_numbers(text, report):
        return template_summary(report), "template"
    return text, "model"
