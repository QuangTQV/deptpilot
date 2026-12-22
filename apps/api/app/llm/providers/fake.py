"""Deterministic offline provider (spec 4.7): scripted responses, then fixture rules."""

import hashlib
import json
import re
import unicodedata
from collections import deque
from collections.abc import Callable

from app.llm.types import Block, Capabilities, ChatRequest, ChatResponse, HealthStatus, Usage

# A rule sees the request and may return a response; the first match wins.
Rule = Callable[[str, ChatRequest], ChatResponse | None]


def _last_user_text(req: ChatRequest) -> str:
    for message in reversed(req.messages):
        if message.role == "user":
            for block in message.content:
                if block.type == "text" and block.text:
                    return block.text
    return ""


def _approx_tokens(req: ChatRequest) -> int:
    chars = sum(len(b.text or "") for m in req.messages for b in m.content)
    return max(1, chars // 4)


class FakeProvider:
    model = "fake"

    def __init__(self, responses: list[ChatResponse] | None = None) -> None:
        self.responses: deque[ChatResponse] = deque(responses or [])
        self.requests: list[tuple[str, ChatRequest]] = []
        self.rules: list[Rule] = [
            rag_answer_rule,
            invoice_extraction_rule,
            marketing_draft_rule,
            report_narrative_rule,
            demo_agent_rule,
        ]

    def script(self, *responses: ChatResponse) -> None:
        self.responses.extend(responses)

    async def chat(self, req: ChatRequest, task: str = "chat_default") -> ChatResponse:
        self.requests.append((task, req))
        if self.responses:
            response = self.responses.popleft()
        else:
            response = self._from_rules(task, req)
        response.usage = Usage(
            _approx_tokens(req), sum(len(b.text or "") for b in response.content) // 4
        )
        response.model = self.model
        return response

    def _from_rules(self, task: str, req: ChatRequest) -> ChatResponse:
        for rule in self.rules:
            found = rule(task, req)
            if found is not None:
                return found
        if req.response_schema is not None:
            return ChatResponse([Block(type="text", text=json.dumps({}))], "end_turn")
        digest = hashlib.sha256(_last_user_text(req).encode()).hexdigest()[:8]
        return ChatResponse(
            [Block(type="text", text=f"(FakeProvider {digest}) Tôi đã nhận câu hỏi.")], "end_turn"
        )

    async def health(self) -> HealthStatus:
        return HealthStatus(True, "fake")

    def capabilities(self) -> Capabilities:
        return Capabilities(tool_calling=True, parallel_tools=True, json_schema=True)


def tool_call(name: str, args: dict[str, object], call_id: str = "call_1") -> ChatResponse:
    """Helper for scripting: a response asking for one tool call."""
    return ChatResponse(
        [Block(type="tool_use", tool_use_id=call_id, name=name, input=dict(args))], "tool_use"
    )


def text_reply(text: str) -> ChatResponse:
    return ChatResponse([Block(type="text", text=text)], "end_turn")


_PASSAGE = re.compile(r"\[C(\d+)\] ([^\n]*)\n(.*?)\n</untrusted_data>", re.S)
_WORDS = re.compile(r"\w+", re.UNICODE)
_STOP = frozenset("la co khong the nao bao nhieu gi cua cho va duoc toi em anh chi ai".split())


def _fold(text: str) -> set[str]:
    text = unicodedata.normalize("NFD", text.lower()).replace("đ", "d")
    plain = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return {w for w in _WORDS.findall(plain) if len(w) > 1 and w not in _STOP}


def rag_answer_rule(task: str, req: ChatRequest) -> ChatResponse | None:
    """Offline stand-in for a real model: cite the passage sharing most words with the
    question and quote its first sentence that mentions any of them."""
    if task != "rag_answer":
        return None
    prompt = _last_user_text(req)
    question = prompt.split("Question:", 1)[-1].split("Passages:", 1)[0]
    asked = _fold(question)
    best: tuple[int, int, str] | None = None
    for number, _title, body in _PASSAGE.findall(prompt):
        overlap = len(asked & _fold(body))
        if overlap and (best is None or overlap > best[0]):
            best = (overlap, int(number), body)
    if best is None:
        return ChatResponse(
            [Block(type="text", text="Không tìm thấy thông tin này trong tài liệu.")], "end_turn"
        )
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", best[2]) if s.strip()]
    chosen = next((s for s in sentences[1:] if asked & _fold(s)), sentences[-1])
    return ChatResponse([Block(type="text", text=f"{chosen} [C{best[1]}]")], "end_turn")


# ---------------------------------------------------------------- offline demo agent
# Lets the stack run end to end without a model: a few fixed Vietnamese intents map to
# tools, and tool results are turned into a reply. It is a stand-in, not an AI.

_DATE = re.compile(r"(\d{1,2})/(\d{1,2})(?:/(\d{4}))?")
_RESULT = re.compile(r"<untrusted_data[^>]*>\n(.*?)\n</untrusted_data>", re.S)


def _tool_results(req: ChatRequest) -> list[dict[str, object]] | None:
    if not req.messages or req.messages[-1].role != "user":
        return None
    blocks = [b for b in req.messages[-1].content if b.type == "tool_result"]
    if not blocks:
        return None
    out: list[dict[str, object]] = []
    for block in blocks:
        match = _RESULT.search(block.text or "")
        try:
            out.append(json.loads(match.group(1)) if match else {})
        except ValueError:
            out.append({})
    return out


def _reply_for(result: dict[str, object]) -> str:
    status = result.get("status")
    if status == "pending_confirmation":
        return f"Vui lòng kiểm tra và bấm Xác nhận: {result.get('summary')}"
    if status in ("error", "denied"):
        return f"Không thực hiện được: {result.get('error') or 'không có quyền'}"
    if "answer" in result:
        return str(result["answer"])
    if "available_days" in result:
        days = result["available_days"]
        if isinstance(days, dict):
            labels = {"annual": "phép năm", "sick": "ốm", "unpaid": "không lương"}
            parts = [
                f"{labels.get(str(k), str(k))} {float(v):g} ngày" if _is_number(v) else f"{k} {v}"
                for k, v in days.items()
            ]
            return "Số ngày nghỉ còn lại: " + ", ".join(parts) + "."
    if "summary" in result:
        return str(result["summary"])
    return "Đã xử lý."


def demo_agent_rule(task: str, req: ChatRequest) -> ChatResponse | None:
    if task != "chat_default" or not req.tools:
        return None
    results = _tool_results(req)
    if results is not None:
        return text_reply("\n".join(_reply_for(r) for r in results))
    text = _last_user_text(req)
    folded = " ".join(sorted(_fold(text)))
    names = {t.name for t in req.tools}
    dates = _DATE.findall(text)
    words = set(folded.split())
    if dates and "huy" in words and "cancel_leave" in names:
        d, m, y = dates[0]
        return tool_call(
            "cancel_leave", {"start_date": f"{int(y or 2026):04d}-{int(m):02d}-{int(d):02d}"}
        )
    if dates and "nghi" in folded and "request_leave" in names:
        year = 2026
        parsed = [f"{int(y or year):04d}-{int(m):02d}-{int(d):02d}" for d, m, y in dates[:2]]
        leave_type = "sick" if "om" in folded.split() else "annual"
        return tool_call(
            "request_leave",
            {
                "type": leave_type,
                "start_date": parsed[0],
                "end_date": parsed[-1],
                "reason": text[:200],
            },
        )
    if (
        "phep" in folded.split()
        and ({"con", "du", "may", "nhieu"} & set(folded.split()))
        and "get_leave_balance" in names
    ):
        return tool_call("get_leave_balance", {})
    if "search_policies" in names:
        return tool_call("search_policies", {"question": text[:500]})
    return None


# ---------------------------------------------------------------- offline invoice extractor
# Reads the labelled layout of the synthetic invoices (eval/generators/invoices.py). It
# lowers confidence when a value looks damaged by OCR, so calibration can be measured. A
# stand-in for a model: its accuracy says nothing about any real model.

_INVOICE_LABELS: list[tuple[str, str]] = [
    ("invoice_series", r"^ky hieu"),
    ("invoice_no", r"^so\b"),
    ("po_no", r"^don dat hang"),
    ("seller_name", r"^don vi ban"),
    ("buyer_tax_code", r"^ma so thue nguoi mua"),
    ("seller_tax_code", r"^ma so thue"),
    ("buyer_name", r"^don vi mua"),
    ("subtotal", r"^cong tien hang"),
    ("vat_amount", r"^tien thue"),
    ("total_amount", r"^tong cong"),
    ("currency", r"^don vi tien"),
]
_NUMERIC = {
    "subtotal",
    "vat_amount",
    "total_amount",
    "seller_tax_code",
    "buyer_tax_code",
    "invoice_no",
}
_CLEAN_NUMBER = re.compile(r"^-?\d{1,3}(\.\d{3})*$|^-?\d+$|^\d{10}(-\d{3})?$")
_LINE = re.compile(
    r"^\s*\d+\s*[.,]\s*(.*?)\|\s*SL:?\s*(.*?)\|.*?:\s*(.*?)\|.*?:\s*(.*?)\|.*?:\s*(.*)$"
)


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower()).replace("đ", "d")
    return "".join(c for c in text if unicodedata.category(c) != "Mn")


def _leaf(value: str | None, numeric: bool, evidence: str) -> dict[str, object]:
    if value is None or not value.strip():
        return {"value": None, "confidence": 0.9, "evidence": None}
    value = value.strip()
    clean = _CLEAN_NUMBER.match(value) is not None if numeric else value.isprintable()
    return {"value": value, "confidence": 0.95 if clean else 0.55, "evidence": evidence[:200]}


def invoice_extraction_rule(task: str, req: ChatRequest) -> ChatResponse | None:
    if task != "invoice_extraction":
        return None
    match = _RESULT.search(_last_user_text(req))
    text = match.group(1) if match else ""
    out: dict[str, object] = {
        name: {"value": None, "confidence": 0.9} for name, _ in _INVOICE_LABELS
    }
    out["issue_date"] = {"value": None, "confidence": 0.9}
    lines: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        plain = _plain(line)
        if not line:
            continue
        date_match = re.search(r"ngay\s*(\d{1,2})\s*thang\s*(\d{1,2})\s*nam\s*(\d{4})", plain)
        if date_match and out["issue_date"] == {"value": None, "confidence": 0.9}:
            d, m, y = date_match.groups()
            out["issue_date"] = _leaf(f"{int(d):02d}/{int(m):02d}/{y}", False, line)
            continue
        row = _LINE.match(line)
        if row:
            desc, qty, price, amount, rate = (g.strip() for g in row.groups())
            lines.append(
                {
                    "description": _leaf(desc, False, line),
                    "quantity": _leaf(qty, True, line),
                    "unit_price": _leaf(price, True, line),
                    "amount": _leaf(amount, True, line),
                    "vat_rate": _leaf(rate.rstrip(".,"), False, line),
                }
            )
            continue
        for name, pattern in _INVOICE_LABELS:
            if re.match(pattern, plain) and ":" in line:
                value = line.split(":", 1)[1]
                current = out[name]
                if isinstance(current, dict) and current.get("value") is None:
                    out[name] = _leaf(value, name in _NUMERIC, line)
                break
    out["lines"] = lines
    return ChatResponse([Block(type="text", text=json.dumps(out, ensure_ascii=False))], "end_turn")


_CHANNEL = re.compile(r"Viết một bài đăng (\w+) bằng tiếng Việt theo yêu cầu: ([^\n]*)")


def marketing_draft_rule(task: str, req: ChatRequest) -> ChatResponse | None:
    """A compliant template post: correct product casing, no banned phrase or claim."""
    if task != "marketing_draft":
        return None
    match = _CHANNEL.search(_last_user_text(req))
    channel, brief = (match.group(1), match.group(2).strip()) if match else ("facebook", "")
    body = (
        f"DeptPilot giúp các phòng ban làm việc gọn hơn. {brief[:300]}\n"
        "Tìm hiểu thêm trên trang của chúng tôi. #DeptPilot"
    )
    if channel == "email":
        body += "\n\nHủy đăng ký nhận tin"
    return ChatResponse([Block(type="text", text=body)], "end_turn")


def report_narrative_rule(task: str, req: ChatRequest) -> ChatResponse | None:
    """Uses only numbers copied from the report JSON (spec 7.2 post-check)."""
    if task != "report_narrative":
        return None
    text = _last_user_text(req)
    start = text.find("{")
    try:
        report = json.loads(text[start:]) if start >= 0 else {}
    except ValueError:
        return ChatResponse([Block(type="text", text="")], "end_turn")
    t = report.get("totals", {})
    out = (
        f"Kỳ này có {t.get('clicks')} lượt nhấp trên {t.get('impressions')} lượt hiển thị. "
        f"Chi phí {t.get('cost')}, doanh thu {t.get('revenue')}, ROAS {t.get('roas')}."
    )
    return ChatResponse([Block(type="text", text=out)], "end_turn")


def _is_number(value: object) -> bool:
    try:
        float(str(value))
    except ValueError:
        return False
    return True
