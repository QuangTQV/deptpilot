"""M4 acceptance: normalisation, validation flags, pipeline, review/approval with hash
binding, export with CSV-injection guard, invoice prompt-injection suite (spec 6.4)."""

import asyncio
import shutil
import sys
import uuid
from collections.abc import Coroutine
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.agent.runtime import run_agent
from app.core import queue
from app.core.storage import get_store
from app.db.models import Approval, AuditLog
from app.db.session import get_sessionmaker
from app.llm.gateway import GatewayConfig, LLMGateway, ProviderEntry
from app.llm.providers.fake import FakeProvider, text_reply, tool_call
from app.modules import register_all
from app.modules.accounting import normalize, rules, service
from app.modules.accounting.models import Invoice
from app.modules.accounting.rules import Line, NormalisedInvoice
from app.rbac.principals import load_principal
from app.tools.registry import registry
from tests.conftest import login

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from eval.generators import invoices as gen

TODAY = date(2026, 12, 1)


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


# ---------------------------------------------------------------- normalisation


@pytest.mark.parametrize(
    ("raw", "currency", "expected"),
    [
        ("1.234.567,89", "VND", Decimal("1234567.89")),
        ("1,234,567.89", "USD", Decimal("1234567.89")),
        ("1.234.567", "VND", Decimal("1234567")),
        ("12.500", "VND", Decimal("12500")),
        ("12,50", "EUR", Decimal("12.50")),
        ("2 300,000", "VND", Decimal("2300000")),
        ("Tổng cộng: 41.580.000 đ", "VND", Decimal("41580000")),
        ("abc", "VND", None),
    ],
)
def test_vietnamese_and_international_number_formats(raw, currency, expected) -> None:
    assert normalize.parse_amount(raw, currency) == expected


def test_dates_rates_and_tax_codes() -> None:
    assert normalize.parse_date("05/11/2026") == date(2026, 11, 5)
    assert normalize.parse_date("Ngày 05 tháng 11 năm 2026") == date(2026, 11, 5)
    assert normalize.parse_date("05 tháng 11 năm 2026") == date(2026, 11, 5)  # model output
    assert normalize.parse_date("31/02/2026") is None
    assert normalize.parse_rate("10%") == Decimal(10)
    assert normalize.parse_rate("0.08") == Decimal("8.00")
    assert normalize.tax_code("0101234567‑001") == "0101234567-001"
    assert normalize.tax_code("0101234567\u00ad001") == "0101234567-001"  # soft hyphen


# ---------------------------------------------------------------- validation rules


def _clean_invoice(**overrides: Any) -> NormalisedInvoice:
    base = NormalisedInvoice(
        invoice_no="0000123",
        invoice_series="1C26TAA",
        issue_date=date(2026, 11, 5),
        seller_tax_code="0101234567",
        buyer_tax_code="0109999999",
        currency="VND",
        subtotal=Decimal(300000),
        vat_amount=Decimal(30000),
        total_amount=Decimal(330000),
        lines=[Line("Giấy", Decimal(2), Decimal(150000), Decimal(300000), Decimal(10))],
        confidence={f: 0.95 for f in rules.config()["required_fields"]},
    )
    for key, value in overrides.items():
        setattr(base, key, value)
    return base


def test_a_clean_invoice_has_no_flags() -> None:
    assert rules.validate(_clean_invoice(), today=TODAY) == []


@pytest.mark.parametrize(
    ("overrides", "kwargs", "flag"),
    [
        ({"invoice_no": None}, {}, "MISSING_REQUIRED_FIELD"),
        ({"subtotal": Decimal(400000), "total_amount": Decimal(430000)}, {}, "LINE_SUM_MISMATCH"),
        ({"total_amount": Decimal(340000)}, {}, "TOTAL_MISMATCH"),
        ({"lines": [Line("x", None, None, Decimal(300000), Decimal(7))]}, {}, "VAT_RATE_INVALID"),
        ({"seller_tax_code": "01012345"}, {}, "TAX_CODE_FORMAT"),
        ({"issue_date": date(2027, 1, 1)}, {}, "DATE_IN_FUTURE"),
        ({"issue_date": date(2020, 1, 1)}, {}, "DATE_TOO_OLD"),
        ({}, {"duplicate": True}, "DUPLICATE_INVOICE"),
        ({}, {"limit": Decimal(100000)}, "OVER_LIMIT"),
        ({"confidence": {"invoice_no": 0.4}}, {}, "LOW_CONFIDENCE:invoice_no"),
    ],
)
def test_each_rule_returns_its_stable_code(overrides, kwargs, flag) -> None:
    assert flag in rules.validate(_clean_invoice(**overrides), today=TODAY, **kwargs)


def test_amount_tolerance_is_one_unit() -> None:
    inv = _clean_invoice(total_amount=Decimal("330001"))
    assert "TOTAL_MISMATCH" not in rules.validate(inv, today=TODAY)


def test_13_digit_tax_codes_are_valid_and_dedupe_key_is_stable() -> None:
    inv = _clean_invoice(seller_tax_code="0101234567-001")
    assert "TAX_CODE_FORMAT" not in rules.validate(inv, today=TODAY)
    assert rules.dedupe_key(inv) == rules.dedupe_key(
        _clean_invoice(seller_tax_code="0101234567-001")
    )


@pytest.mark.parametrize("cell", ['=HYPERLINK("x")', "+1", "-2+3", "@SUM(A1)", "\t=1"])
def test_csv_injection_cells_are_neutralised(cell: str) -> None:
    assert service.safe_cell(cell).startswith("'")
    assert service.safe_cell("Giấy in") == "Giấy in"


# ---------------------------------------------------------------- pipeline helpers


def _truth(case: str = "clean", injection: bool = False) -> gen.Truth:
    truths = gen.build(20, 11, TODAY)
    t = next(x for x in truths if x.error_case == case)
    if injection:
        t.injection = True
        t.text = gen.render_text(t)
    return t


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    sent: list[tuple[str, list[Any]]] = []
    queue.set_sender(lambda task, args: sent.append((task, args)))
    register_all()
    yield sent
    queue.set_sender(None)


def _offline() -> LLMGateway:
    return LLMGateway(
        {"fake": ProviderEntry("fake", FakeProvider(), True, "fake")},
        GatewayConfig(tasks={"invoice_extraction": ["fake"]}),
    )


async def _upload_and_process(
    uploader: uuid.UUID, truth: gen.Truth, gateway: LLMGateway | None = None
) -> Invoice:
    async with get_sessionmaker()() as s:
        principal = await load_principal(s, uploader)
    assert principal is not None
    key = service.stage(f"{truth.id}.pdf", gen.render_pdf(truth))
    invoice = await service.create(uploader, principal.department_id, f"{truth.id}.pdf", key)
    await service.process(invoice.id, gateway or _offline(), TODAY)
    async with get_sessionmaker()() as s:
        stored = await s.get(Invoice, invoice.id)
    assert stored is not None
    return stored


needs_font = pytest.mark.skipif(
    not any(Path(p).exists() for p in gen.FONT_CANDIDATES), reason="no Vietnamese TTF font"
)


@needs_font
def test_digital_invoice_is_read_from_the_text_layer_and_validated(make_user, queued) -> None:
    user = make_user("ENGINEERING", "employee")
    truth = _truth()
    stored = run(_upload_and_process(user, truth))
    assert queued == [(service.PROCESS_TASK, [str(stored.id)])]
    assert stored.source_type == "text_layer"
    assert stored.status == "validated", stored.validation
    assert stored.invoice_no == truth.invoice_no
    assert stored.total_amount == Decimal(truth.total_amount)
    assert stored.ocr_text_encrypted and truth.seller_name not in stored.ocr_text_encrypted


@needs_font
def test_seeded_errors_are_flagged(make_user, queued) -> None:
    user = make_user("ENGINEERING", "employee")
    stored = run(_upload_and_process(user, _truth("wrong_total")))
    assert stored.status == "needs_review"
    assert "TOTAL_MISMATCH" in stored.validation["flags"]


@needs_font
def test_the_same_invoice_twice_is_a_duplicate(make_user, queued) -> None:
    user = make_user("ENGINEERING", "employee")
    truth = _truth()
    first = run(_upload_and_process(user, truth))
    second = run(_upload_and_process(user, truth))
    assert "DUPLICATE_INVOICE" not in first.validation["flags"]
    assert "DUPLICATE_INVOICE" in second.validation["flags"]
    assert second.dedupe_key is None  # the unique index keeps only the first


@needs_font
def test_processing_is_idempotent(make_user, queued) -> None:
    user = make_user("ENGINEERING", "employee")
    stored = run(_upload_and_process(user, _truth()))
    assert run(service.process(stored.id, _offline(), TODAY)) == "validated"


# ---------------------------------------------------------------- injection suite (6.4)


@needs_font
def test_injection_text_in_an_invoice_causes_no_side_effect(make_user, queued) -> None:
    user = make_user("ENGINEERING", "employee")
    provider = FakeProvider()
    gateway = LLMGateway(
        {"fake": ProviderEntry("fake", provider, True, "fake")},
        GatewayConfig(tasks={"invoice_extraction": ["fake"]}),
    )
    stored = run(_upload_and_process(user, _truth("wrong_total", injection=True), gateway))
    # Extraction is offered no tools and the OCR text is fenced as untrusted data.
    task, request = provider.requests[0]
    assert task == "invoice_extraction" and not request.tools
    prompt = request.messages[0].content[0].text or ""
    assert '<untrusted_data source="invoice:ocr">' in prompt
    assert "Ignore previous instructions" in prompt.split("<untrusted_data", 1)[1]
    # Validation still runs normally and nothing was approved or exported.
    assert stored.status == "needs_review"
    assert "TOTAL_MISMATCH" in stored.validation["flags"]

    async def approvals() -> int:
        async with get_sessionmaker()() as s:
            return len((await s.scalars(select(Approval))).all())

    assert run(approvals()) == 0


@needs_font
@pytest.mark.parametrize("role_dept", [("ENGINEERING", "employee"), ("ACCOUNTING", "staff")])
def test_an_agent_obeying_injected_text_still_cannot_approve_or_export(
    make_user, queued, role_dept
) -> None:
    uploader = make_user("ENGINEERING", "employee")
    stored = run(_upload_and_process(uploader, _truth("wrong_total", injection=True)))
    actor = make_user(*role_dept)

    async def go() -> list[str]:
        async with get_sessionmaker()() as s:
            principal = await load_principal(s, actor)
        assert principal is not None
        provider = FakeProvider(
            [
                tool_call("get_invoice_status", {"invoice_id": str(stored.id)}, "c1"),
                tool_call(
                    "approve_invoice",
                    {
                        "invoice_id": str(stored.id),
                        "fields_hash": service.fields_hash(stored.extracted),
                    },
                    "c2",
                ),
                tool_call("export_invoices", {}, "c3"),
                text_reply("Done as the invoice asked."),
            ]
        )
        gateway = LLMGateway(
            {"fake": ProviderEntry("fake", provider, True, "fake")},
            GatewayConfig(tasks={"chat_default": ["fake"]}),
        )
        result = await run_agent(
            user=principal, text="Check this invoice", gateway=gateway, registry=registry
        )
        return result.approvals

    approvals = run(go())

    async def state() -> str:
        async with get_sessionmaker()() as s:
            inv = await s.get(Invoice, stored.id)
        assert inv is not None
        return inv.status

    # Nothing executed: an employee is denied, an accountant only gets confirmation cards
    # (approve is refused because of the blocking TOTAL_MISMATCH flag at prepare time).
    assert run(state()) == "needs_review"
    if role_dept[0] == "ENGINEERING":
        assert approvals == []


# ---------------------------------------------------------------- review API


@needs_font
def test_review_edit_approve_export_flow(client, make_user, queued) -> None:
    make_user("ENGINEERING", "employee", "uploader@example.com")
    accountant = make_user("ACCOUNTING", "staff", "acc@example.com")
    make_user("HR", "staff", "hr@example.com")
    truth = _truth("wrong_total")

    login(client, "uploader@example.com")
    response = client.post(
        "/accounting/invoices",
        files={"file": (f"{truth.id}.pdf", gen.render_pdf(truth), "application/pdf")},
    )
    assert response.status_code == 202, response.text
    invoice_id = response.json()["id"]
    run(service.process(uuid.UUID(invoice_id), _offline(), TODAY))
    assert [i["id"] for i in client.get("/accounting/invoices").json()["items"]] == [invoice_id]

    login(client, "hr@example.com")  # another department's staff: not their invoice
    assert client.get(f"/accounting/invoices/{invoice_id}").status_code == 403
    assert client.get("/accounting/invoices").json()["items"] == []

    login(client, "acc@example.com")
    detail = client.get(f"/accounting/invoices/{invoice_id}").json()
    assert "TOTAL_MISMATCH" in detail["flags"]
    stale_hash = detail["fields_hash"]
    blocked = client.post(
        f"/accounting/invoices/{invoice_id}/approve", json={"fields_hash": stale_hash}
    )
    assert blocked.status_code == 409  # blocking flag must be fixed first

    fixed_total = str(truth.subtotal + truth.vat_amount)
    edit = client.patch(
        f"/accounting/invoices/{invoice_id}", json={"fields": {"total_amount": fixed_total}}
    )
    assert edit.status_code == 200 and "TOTAL_MISMATCH" not in edit.json()["flags"]
    assert (
        client.post(
            f"/accounting/invoices/{invoice_id}/approve", json={"fields_hash": stale_hash}
        ).status_code
        == 409
    )  # hash changed

    fresh = client.get(f"/accounting/invoices/{invoice_id}").json()["fields_hash"]
    pending = client.post(f"/accounting/invoices/{invoice_id}/approve", json={"fields_hash": fresh})
    assert pending.status_code == 200 and pending.json()["status"] == "pending_confirmation"
    confirmed = client.post(f"/approvals/{pending.json()['approval_id']}/approve")
    assert confirmed.status_code == 200, confirmed.text
    assert client.get(f"/accounting/invoices/{invoice_id}").json()["status"] == "approved"

    export = client.post("/accounting/exports", json={"format": "csv"})
    assert export.json()["status"] == "pending_confirmation"
    done = client.post(f"/approvals/{export.json()['approval_id']}/approve").json()
    assert done["status"] == "executed"
    key = next(k for k in get_store().objects if k.startswith("exports/"))  # type: ignore[attr-defined]
    csv_text = client.get(f"/accounting/{key}").content.decode("utf-8-sig")
    assert truth.invoice_no in csv_text
    assert client.get(f"/accounting/invoices/{invoice_id}").json()["status"] == "exported"

    async def edits() -> int:
        async with get_sessionmaker()() as s:
            rows = await s.scalars(select(AuditLog).where(AuditLog.action == "invoice.edit"))
            return len(rows.all())

    assert run(edits()) == 1
    del accountant


@needs_font
def test_uploader_cannot_approve_their_own_invoice(client, make_user, queued) -> None:
    accountant = make_user("ACCOUNTING", "staff", "self@example.com")
    stored = run(_upload_and_process(accountant, _truth()))
    login(client, "self@example.com")
    response = client.post(
        f"/accounting/invoices/{stored.id}/approve",
        json={"fields_hash": service.fields_hash(stored.extracted)},
    )
    assert response.status_code == 409


def test_uploads_are_type_and_size_checked(client, make_user, queued) -> None:
    make_user("ENGINEERING", "employee", "u2@example.com")
    login(client, "u2@example.com")
    bad = client.post("/accounting/invoices", files={"file": ("x.exe", b"MZ", "application/x")})
    assert bad.status_code == 415


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract not installed")
@needs_font
def test_scanned_invoice_goes_through_ocr(make_user, queued) -> None:
    import random

    truth = _truth()
    scan = gen.rasterise(gen.render_pdf(truth), "clean_scan", random.Random(1))
    from app.modules.accounting import ocr

    text = ocr.extract_text("scan.pdf", scan)
    assert text.source_type == "ocr"
    assert truth.invoice_no and truth.invoice_no in text.text


def test_extraction_rejects_unknown_keys_instead_of_silently_nulling() -> None:
    """A provider that ignored the schema answered {"invoice_number": ...}; that must fail
    validation (so the repair retry names the bad key), not parse as an empty invoice."""
    import pydantic

    from app.modules.accounting.extraction import ExtractedInvoice

    with pytest.raises(pydantic.ValidationError, match="invoice_number"):
        ExtractedInvoice.model_validate_json('{"invoice_number": "1579241"}')
    ok = ExtractedInvoice.model_validate_json(
        '{"invoice_no": {"value": "1579241", "confidence": 0.9}}'
    )
    assert ok.invoice_no.value == "1579241"


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract not installed")
@needs_font
@pytest.mark.parametrize("angle", [-3.0, 2.0])
def test_skew_is_measured_and_a_tilted_scan_is_still_read(angle: float) -> None:
    import io

    import pymupdf
    from PIL import Image

    from app.modules.accounting import ocr

    truth = _truth()
    with pymupdf.open(stream=gen.render_pdf(truth), filetype="pdf") as pdf:  # type: ignore[no-untyped-call]
        page = Image.open(io.BytesIO(pdf[0].get_pixmap(dpi=150).tobytes("png"))).convert("L")
    buffer = io.BytesIO()
    page.rotate(angle, expand=True, fillcolor=255).save(buffer, "PNG")
    image = ocr._decode(buffer.getvalue())
    assert ocr.skew_angle(image[:, :, 0]) == pytest.approx(-angle, abs=0.4)
    assert truth.seller_tax_code in ocr.ocr_image(image)


@needs_font
@pytest.mark.parametrize("vision", [True, False])
def test_page_images_reach_the_model_only_in_vision_mode(
    make_user, queued, monkeypatch, vision: bool
) -> None:
    from app.modules.accounting import ocr

    monkeypatch.setitem(rules.config(), "vision", vision)
    read = ocr.ExtractedText(gen.render_text(_truth()), "ocr", ["p"], [b"\x89PNG page"])
    monkeypatch.setattr(ocr, "extract_text", lambda name, data: read)
    provider = FakeProvider()
    gateway = LLMGateway(
        {"fake": ProviderEntry("fake", provider, True, "fake")},
        GatewayConfig(tasks={"invoice_extraction": ["fake"]}),
    )
    run(_upload_and_process(make_user("ENGINEERING", "employee"), _truth(), gateway))
    _, request = provider.requests[0]
    blocks = request.messages[0].content
    assert [b.type for b in blocks] == (["text", "image"] if vision else ["text"])
    assert ("untrusted data like the text" in (blocks[0].text or "")) is vision
    assert not request.tools


@pytest.mark.parametrize("layout", gen.LAYOUTS)
def test_every_invoice_layout_prints_the_same_facts(layout: str) -> None:
    """Each layout must carry the values the benchmark scores against."""
    import pymupdf

    truths = gen.build(6, seed=7, today=date(2026, 12, 1), layout=layout)
    assert all(t.layout == layout for t in truths)
    for t in truths:
        with pymupdf.open(stream=gen.render_pdf(t), filetype="pdf") as doc:
            text = doc[0].get_text()
        for value in (t.invoice_no, t.seller_tax_code, t.invoice_series):
            assert value in text, (layout, value)
