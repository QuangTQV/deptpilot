"""Three-way matching: pairing rules, comparisons, and the order → receipt → invoice flow."""

import asyncio
import uuid
from decimal import Decimal
from typing import Any

import pytest

from app.core import queue
from app.db.session import get_sessionmaker
from app.modules import register_all
from app.modules.accounting import extraction, matching, normalize, service
from app.modules.accounting.matching import BilledLine, MatchConfig, OrderLine, match, text_score
from app.modules.accounting.models import Invoice
from app.modules.accounting.rules import Line, NormalisedInvoice
from tests.conftest import login
from tests.test_m4_accounting import TODAY

D = Decimal
VENDOR = "0101234567"
ABBR = {"bp": "ban phim", "kd": "khong day"}


def order(*rows: tuple[str, int, int, int], billed: int = 0) -> list[OrderLine]:
    return [
        OrderLine(str(i), d, D(q), D(p), D(10), D(r), D(billed))
        for i, (d, q, p, r) in enumerate(rows)
    ]


def bill(description: str, quantity: int = 1, price: int = 1000, vat: int = 10) -> BilledLine:
    return BilledLine(description, D(quantity), D(price), D(vat))


# ---------------------------------------------------------------- pairing


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Giấy A4 70gsm", "Giấy A3 70gsm"),
        ("Giấy A4 70 gsm", "Giấy A4 80gsm"),
        ("Mực HP 107A", "Mực HP 136A"),
        ("Lavie 500 ml", "Lavie 350ml"),
    ],
)
def test_a_different_specification_is_a_different_product(a: str, b: str) -> None:
    assert text_score(a, b) == 0.0


def test_accents_abbreviations_and_unit_spacing_do_not_matter() -> None:
    assert text_score("Giay A4 70 gsm", "Giấy A4 70gsm") == pytest.approx(1.0)
    assert text_score("BP KD Logitech K380", "Bàn phím không dây Logitech K380", ABBR) > 0.95


def test_a_wrong_price_still_pairs_so_that_it_can_be_reported() -> None:
    result = match([bill("Giay A4", 2, 1200)], order(("Giấy A4", 2, 1000, 2)))
    assert result.lines[0].order_line_id == "0"
    assert result.flags == [matching.PO_PRICE_OVER]
    assert result.overcharge == D(400)


def test_an_equal_price_never_pairs_unrelated_items() -> None:
    result = match([bill("Phí vận chuyển")], order(("Giấy in A4", 5, 1000, 5)))
    assert result.flags == [matching.PO_ITEM_UNMATCHED]


def test_look_alikes_are_reported_instead_of_guessed() -> None:
    lines = order(("Ghế xoay đen", 5, 1000, 5), ("Ghế xoay xám", 5, 1000, 5))
    result = match([bill("Ghế xoay")], lines)
    assert matching.PO_ITEM_AMBIGUOUS in result.flags
    assert set(result.lines[0].candidates) == {"0", "1"}
    aliased = match([bill("Ghế xoay")], lines, aliases={"ghe xoay": "ghe xoay xam"})
    assert aliased.flags == [] and aliased.lines[0].order_line_id == "1"


# ---------------------------------------------------------------- comparison


def test_billing_more_than_received_counts_earlier_invoices_and_split_lines() -> None:
    result = match([bill("Giấy A4", 3)], order(("Giấy A4", 10, 1000, 6), billed=5))
    assert result.flags == [matching.PO_QTY_OVER_RECEIVED]
    assert result.overcharge == D(2000)  # 5 billed + 3 now - 6 received
    split = match([bill("Giấy A4", 4), bill("Giấy A4", 4)], order(("Giấy A4", 10, 1000, 6)))
    assert [ln.issues for ln in split.lines] == [[], [matching.PO_QTY_OVER_RECEIVED]]


def test_excess_units_are_not_charged_twice_when_the_price_is_wrong_too() -> None:
    result = match([bill("Giấy A4", 5, 1100)], order(("Giấy A4", 5, 1000, 4)))
    assert set(result.flags) == {matching.PO_QTY_OVER_RECEIVED, matching.PO_PRICE_OVER}
    assert result.overcharge == D(1100 + 4 * 100)


def test_unreadable_quantity_or_price_never_passes_silently() -> None:
    line = BilledLine("Giấy A4", None, D(1000))
    assert match([line], order(("Giấy A4", 1, 1000, 1))).flags == [matching.PO_LINE_INCOMPLETE]


def test_vat_difference_and_price_tolerance() -> None:
    rows = order(("Giấy A4", 1, 1000, 1))
    assert match([bill("Giấy A4", 1, 1005)], rows).flags == []
    assert match([bill("Giấy A4", 1, 1000, 8)], rows).flags == [matching.PO_VAT_MISMATCH]
    strict = MatchConfig(price_tolerance_pct=D(0))
    assert match([bill("Giấy A4", 1, 1005)], rows, cfg=strict).flags == [matching.PO_PRICE_OVER]


def test_order_numbers_are_normalised() -> None:
    assert normalize.po_number("po 2026‑014") == "PO-2026-014"
    assert normalize.po_number(" - ") is None


# ---------------------------------------------------------------- the whole flow


@pytest.fixture
def people(client, make_user):  # type: ignore[no-untyped-def]
    queue.set_sender(lambda task, args: None)
    register_all()
    make_user("ACCOUNTING", "staff", "acc@example.com")
    make_user("ACCOUNTING", "manager", "boss@example.com")
    make_user("MARKETING", "staff", "mkt@example.com")
    yield make_user("ENGINEERING", "employee", "uploader@example.com")
    queue.set_sender(None)


def _order(client: Any, quantity: str = "10", po_no: str = "PO-1") -> dict[str, Any]:
    login(client, "acc@example.com")
    created = client.post(
        "/accounting/orders",
        json={
            "po_no": po_no,
            "department": "MARKETING",
            "vendor_name": "Công ty Giấy",
            "vendor_tax_code": VENDOR,
            "lines": [
                {
                    "description": "Giấy in A4 Double A 70gsm",
                    "quantity": quantity,
                    "unit_price": "85000",
                    "vat_rate": "10",
                }
            ],
        },
    )
    assert created.status_code == 201, created.text
    detail: dict[str, Any] = client.get(f"/accounting/orders/{created.json()['id']}").json()
    return detail


def _receive(client: Any, po: dict[str, Any], quantity: str, who: str = "mkt@example.com") -> Any:
    login(client, who)
    return client.post(
        f"/accounting/orders/{po['id']}/receipts",
        json={"lines": [{"po_line_id": po["lines"][0]["id"], "quantity": quantity}]},
    )


def _invoice(
    uploader: uuid.UUID,
    number: str,
    quantity: int,
    price: int = 85_000,
    po_no: str | None = "PO-1",
    name: str = "Giay A4 Double A 70 gsm",
) -> str:
    """Store an invoice as extraction would, without rendering a PDF."""
    amount = D(quantity * price)
    vat = amount / 10
    inv = NormalisedInvoice(
        invoice_no=number,
        issue_date=TODAY,
        po_no=po_no,
        seller_tax_code=VENDOR,
        subtotal=amount,
        vat_amount=vat,
        total_amount=amount + vat,
        lines=[Line(name, D(quantity), D(price), amount, D(10))],
        confidence=dict.fromkeys(extraction.ExtractedInvoice.model_fields, 0.95),
    )

    async def go() -> str:
        from app.rbac.principals import load_principal

        async with get_sessionmaker()() as s:
            principal = await load_principal(s, uploader)
        assert principal is not None
        invoice = await service.create(uploader, principal.department_id, "a.pdf", "x")
        await service._apply(invoice.id, inv, TODAY, {})
        return str(invoice.id)

    return asyncio.run(go())


def _detail(client: Any, invoice_id: str) -> dict[str, Any]:
    data: dict[str, Any] = client.get(f"/accounting/invoices/{invoice_id}").json()
    return data


def _request(client: Any, invoice_id: str, **extra: Any) -> Any:
    body = {"fields_hash": _detail(client, invoice_id)["fields_hash"], **extra}
    return client.post(f"/accounting/invoices/{invoice_id}/approve", json=body)


def _confirm(client: Any, response: Any) -> Any:
    assert response.status_code == 200, response.text
    return client.post(f"/approvals/{response.json()['approval_id']}/approve")


def test_order_receipt_invoice_flow(client, people) -> None:
    po = _order(client)
    invoice = _invoice(people, "1", 6)
    login(client, "acc@example.com")
    assert _detail(client, invoice)["flags"] == ["PO_QTY_OVER_RECEIVED"]  # nothing arrived yet
    assert _request(client, invoice).status_code == 409

    received = _receive(client, po, "6")
    assert received.status_code == 201 and received.json()["invoices_refreshed"] == 1
    login(client, "acc@example.com")
    detail = _detail(client, invoice)
    assert detail["flags"] == [] and detail["status"] == "validated"
    assert detail["match"]["lines"][0]["source"] == "text"
    assert _confirm(client, _request(client, invoice)).json()["status"] == "executed"
    billed = client.get(f"/accounting/orders/{po['id']}").json()["lines"][0]["billed"]
    assert D(billed) == 6


def test_two_invoices_for_the_same_goods_cannot_both_be_approved(client, people) -> None:
    po = _order(client)
    _receive(client, po, "6")
    first, second = _invoice(people, "1", 6), _invoice(people, "2", 6)
    login(client, "acc@example.com")
    cards = [_request(client, first), _request(client, second)]  # both look fine when requested
    assert _confirm(client, cards[0]).json()["status"] == "executed"
    _confirm(client, cards[1])
    after = _detail(client, second)
    assert after["status"] == "needs_review"
    assert after["flags"] == ["PO_QTY_OVER_RECEIVED"]
    assert after["match"]["overcharge"] == "510000"


def test_concurrent_approvals_of_the_same_goods_let_exactly_one_through(client, people) -> None:
    po = _order(client)
    _receive(client, po, "6")
    ids = [_invoice(people, str(n), 6) for n in range(4)]

    async def race() -> list[Any]:
        async with get_sessionmaker()() as s:
            rows = [await s.get(Invoice, uuid.UUID(i)) for i in ids]
        return await asyncio.gather(
            *(
                service.decide(
                    r.id,
                    people,
                    approve=True,
                    expected_hash=service.fields_hash(r.extracted, r.match),
                )
                for r in rows
                if r is not None
            ),
            return_exceptions=True,
        )

    outcome = asyncio.run(race())
    assert sum(isinstance(o, Invoice) for o in outcome) == 1, outcome
    assert sum(isinstance(o, service.InvoiceError) for o in outcome) == 3


def test_only_a_manager_with_a_reason_accepts_a_price_difference(client, people) -> None:
    po = _order(client)
    _receive(client, po, "6")
    invoice = _invoice(people, "1", 6, price=90_000)
    login(client, "acc@example.com")
    assert _detail(client, invoice)["match"]["overcharge"] == "30000"
    staff = _request(client, invoice, override=True, reason="Nhà cung cấp tăng giá")
    assert staff.status_code == 409
    login(client, "boss@example.com")
    assert _request(client, invoice).status_code == 409
    assert _request(client, invoice, override=True, reason="ok").status_code == 409
    accepted = _request(client, invoice, override=True, reason="Nhà cung cấp tăng giá")
    assert "Nhà cung cấp tăng giá" in accepted.json()["summary"]
    assert _confirm(client, accepted).json()["status"] == "executed"
    assert _detail(client, invoice)["status"] == "approved"


def test_unknown_order_then_order_entered_later(client, people) -> None:
    invoice = _invoice(people, "1", 6, po_no="PO-LATE")
    login(client, "boss@example.com")
    assert _detail(client, invoice)["flags"] == ["PO_NOT_FOUND"]
    assert _request(client, invoice, override=True, reason="x" * 20).status_code == 409
    _order(client, po_no="PO-LATE")
    assert _detail(client, invoice)["flags"] == ["PO_QTY_OVER_RECEIVED"]


def test_a_confirmed_item_name_is_remembered_for_the_vendor(client, people) -> None:
    po = _order(client)
    _receive(client, po, "10")
    odd = "Mã hàng VT-0091"
    first = _invoice(people, "1", 2, name=odd, po_no=None)
    login(client, "acc@example.com")
    assert _detail(client, first)["match"] is None  # names no order: left alone
    linked = client.put(f"/accounting/invoices/{first}/order", json={"po_id": po["id"]})
    assert linked.json()["flags"] == ["PO_ITEM_UNMATCHED"]
    confirmed = client.post(
        f"/accounting/invoices/{first}/items",
        json={"line": 0, "po_line_id": po["lines"][0]["id"]},
    )
    assert confirmed.json()["flags"] == []
    second = _invoice(people, "2", 2, name="mã hàng vt-0091")
    line = _detail(client, second)["match"]["lines"][0]
    assert line["source"] == "alias" and line["issues"] == []


def test_receipts_are_kept_apart_from_ordering(client, people) -> None:
    po = _order(client)
    assert _receive(client, po, "1", "acc@example.com").status_code in (403, 409)
    assert _receive(client, po, "1", "boss@example.com").status_code == 403  # other department
    assert _receive(client, po, "11").status_code == 409  # more than ordered
    assert _receive(client, po, "10").status_code == 201
    assert _receive(client, po, "1").status_code == 409
    login(client, "mkt@example.com")
    assert client.post("/accounting/orders", json={}).status_code == 422
    body: dict[str, Any] = {
        "po_no": "X",
        "department": "MARKETING",
        "vendor_name": "x",
        "vendor_tax_code": VENDOR,
        "lines": [{"description": "a", "quantity": "1", "unit_price": "1"}],
    }
    assert client.post("/accounting/orders", json=body).status_code == 403
    login(client, "acc@example.com")
    assert client.post("/accounting/orders", json=body | {"po_no": "po 1"}).status_code == 409


def test_a_different_vendor_is_flagged(client, people) -> None:
    po = _order(client)
    _receive(client, po, "10")
    invoice = _invoice(people, "1", 1)
    login(client, "acc@example.com")
    edited = client.patch(
        f"/accounting/invoices/{invoice}", json={"fields": {"seller_tax_code": "0999999999"}}
    )
    assert edited.json()["flags"] == ["PO_VENDOR_MISMATCH"]
