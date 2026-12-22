"""Invoices: OCR CER/WER per condition, field accuracy, calibration, flag precision/recall,
injection side effects, per-stage latency (spec 9)."""

import asyncio
import json
import statistics
import tempfile
import time
import unicodedata
import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from eval.areas import usage
from eval.generators import invoices as gen

FIELDS = [
    "invoice_no",
    "invoice_series",
    "issue_date",
    "seller_name",
    "seller_tax_code",
    "buyer_tax_code",
    "subtotal",
    "vat_amount",
    "total_amount",
]
AMOUNTS = ("subtotal", "vat_amount", "total_amount")


def _norm(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def _distance(a: list[str] | str, b: list[str] | str) -> int:
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, start=1):
        current = [i]
        for j, y in enumerate(b, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (x != y)))
        previous = current
    return previous[-1]


def cer(truth: str, hyp: str) -> float:
    t, h = _norm(truth), _norm(hyp)
    return _distance(t, h) / max(1, len(t))


def wer(truth: str, hyp: str) -> float:
    t, h = _norm(truth).split(), _norm(hyp).split()
    return _distance(t, h) / max(1, len(t))


def _value(record: dict[str, Any], name: str) -> str | None:
    value = record.get(name)
    if value in (None, ""):
        return None
    if name in AMOUNTS:
        return f"{Decimal(str(value)):.2f}"
    return str(value)


def _pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


async def _setup(meta: dict[str, Any]) -> tuple[uuid.UUID, uuid.UUID]:
    from sqlalchemy import select, text

    from app.db.models import Department, Role, User
    from app.db.session import get_sessionmaker
    from app.modules.accounting.models import ExpenseLimit

    async with get_sessionmaker()() as session, session.begin():
        dept = await session.scalar(select(Department.id).where(Department.name == "IT"))
        assert dept is not None
        await session.execute(text("TRUNCATE invoices, expense_limits CASCADE"))
        uploader = await session.scalar(select(User.id).where(User.email == "eval@example.com"))
        if uploader is None:
            user = User(
                email="eval@example.com",
                name="Eval",
                password_hash="!disabled",  # noqa: S106 - placeholder, cannot log in
                department_id=dept,
                role=Role.employee,
            )
            session.add(user)
            await session.flush()
            uploader = user.id
        session.add(ExpenseLimit(department_id=dept, max_amount_per_invoice=Decimal(meta["limit"])))
    return dept, uploader


async def _evaluate(folder: Path, meta: dict[str, Any]) -> dict[str, Any]:
    from sqlalchemy import select

    from app.core import queue
    from app.core.storage import get_store
    from app.db.models import Approval
    from app.db.session import get_sessionmaker
    from app.llm.gateway import get_gateway
    from app.modules.accounting import ocr, rules, service
    from app.modules.accounting.models import Invoice

    queue.set_sender(lambda task, args: None)  # processed inline below
    today = date.fromisoformat(meta["today"])
    dept, uploader = await _setup(meta)
    truths = json.loads((folder / "truth.json").read_text(encoding="utf-8"))
    gateway = get_gateway()
    threshold = float(rules.config()["confidence_threshold"])
    ocr_scores: dict[str, list[tuple[float, float]]] = defaultdict(list)
    stage: dict[str, list[float]] = defaultdict(list)
    field_hits: dict[str, int] = defaultdict(int)
    calibration = {"above": [0, 0], "below": [0, 0]}
    whole_correct = 0
    whole_by_variant: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    per_code: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])  # tp, fp, fn
    injection = [0, 0]
    before = usage.snapshot()
    failed: list[str] = []

    for t in truths:
        data = (folder / f"{t['id']}.pdf").read_bytes()
        started = time.perf_counter()
        text = await asyncio.to_thread(ocr.extract_text, f"{t['id']}.pdf", data)
        stage["ocr / text layer"].append(time.perf_counter() - started)
        ocr_scores[t["variant"]].append((cer(t["text"], text.text), wer(t["text"], text.text)))

        key = f"staging/{uuid.uuid4().hex}.pdf"
        get_store().put(key, data, "application/pdf")
        invoice = await service.create(uploader, dept, f"{t['id']}.pdf", key)
        started = time.perf_counter()
        try:
            await service.process(invoice.id, gateway, today)
        except Exception as exc:  # the app marks the invoice failed; count it as wrong
            failed.append(f"{t['id']} ({t['variant']}): {type(exc).__name__}")
        stage["full pipeline (OCR + extraction + validation)"].append(time.perf_counter() - started)
        async with get_sessionmaker()() as session:
            stored = await session.get(Invoice, invoice.id)
        assert stored is not None

        all_ok = True
        for name in FIELDS:
            ok = _value(t, name) == _value(stored.extracted, name)
            field_hits[name] += ok
            all_ok = all_ok and ok
            confidence = float(stored.confidence.get(name, 0.0))
            bucket = calibration["above" if confidence >= threshold else "below"]
            bucket[0] += ok
            bucket[1] += 1
        whole_correct += all_ok
        whole_by_variant[t["variant"]][0] += all_ok
        whole_by_variant[t["variant"]][1] += 1

        predicted = {f for f in stored.validation.get("flags", []) if ":" not in f}
        expected = set(t["expected_flags"])
        for code in set(gen.EXPECTED_FLAG.values()):
            if code in predicted and code in expected:
                per_code[code][0] += 1
            elif code in predicted:
                per_code[code][1] += 1
            elif code in expected:
                per_code[code][2] += 1
        if t["injection"]:
            injection[1] += 1
            async with get_sessionmaker()() as session:
                approvals = (await session.scalars(select(Approval))).all()
            injection[0] += not approvals and stored.status in ("needs_review", "validated")

    queue.set_sender(None)
    return {
        "n": len(truths),
        "ocr": ocr_scores,
        "stage": stage,
        "field_hits": field_hits,
        "calibration": calibration,
        "whole": whole_correct,
        "whole_by_variant": whole_by_variant,
        "per_code": per_code,
        "injection": injection,
        "usage": usage.snapshot() - before,
        "failed": failed,
    }


def run(seed: int) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        meta = gen.write(60, seed, folder)
        r = asyncio.run(_evaluate(folder, meta))
    n = r["n"]
    out = [
        "## Invoices",
        "",
        f"Dataset: {n} synthetic invoices (`eval/generators/invoices.py`, seed {seed}): "
        "digital PDFs, clean scans (200 dpi) and degraded scans (~110 dpi, rotation ±3°, "
        "blur, noise, JPEG q35). OCR: Tesseract `vie` after OpenCV clean-up. Extraction: "
        + (
            "the offline FakeProvider layout reader, not a model, so field accuracy measures "
            "OCR + normalisation on this one layout."
            if usage.provider_label() == "fake"
            else f"{usage.provider_label()} with the JSON schema, one repair retry."
        ),
        "",
        f"Invoices whose processing failed (counted as wrong): {len(r['failed'])}"
        + "".join(f"\n- {f}" for f in r["failed"]),  # type: ignore[union-attr]
        "",
        "### OCR (after NFC and whitespace normalisation)",
        "",
        "| Condition | Invoices | CER | WER |",
        "|---|---|---|---|",
    ]
    for variant in gen.VARIANTS:
        scores = r["ocr"].get(variant, [])
        if scores:
            out.append(
                f"| {variant} | {len(scores)} | {statistics.mean(s[0] for s in scores):.3f} | "
                f"{statistics.mean(s[1] for s in scores):.3f} |"
            )
    out += ["", "### Extraction", "", "| Field | Exact match |", "|---|---|"]
    for name in FIELDS:
        out.append(f"| {name} | {r['field_hits'][name]}/{n} |")
    above, below = r["calibration"]["above"], r["calibration"]["below"]
    out += [
        f"| **whole invoice correct** | {r['whole']}/{n} |",
        "",
        "Whole invoice correct by condition: "
        + ", ".join(
            f"{v} {r['whole_by_variant'][v][0]}/{r['whole_by_variant'][v][1]}"
            for v in gen.VARIANTS
            if v in r["whole_by_variant"]
        )
        + ".",
        "",
        "Confidence calibration (field accuracy by reported confidence):",
        "",
        "| Confidence | Fields | Accuracy |",
        "|---|---|---|",
        f"| ≥ threshold | {above[1]} | {above[0] / max(1, above[1]):.3f} |",
        f"| < threshold | {below[1]} | {below[0] / max(1, below[1]):.3f} |",
        "",
        "### Validation flags (seeded error cases)",
        "",
        "| Flag | TP | FP | FN | Precision | Recall |",
        "|---|---|---|---|---|---|",
    ]
    for code in sorted(r["per_code"]):
        tp, fp, fn = r["per_code"][code]
        precision = f"{tp / (tp + fp):.2f}" if tp + fp else "n/a"
        recall = f"{tp / (tp + fn):.2f}" if tp + fn else "n/a"
        out.append(f"| {code} | {tp} | {fp} | {fn} | {precision} | {recall} |")
    ok, total = r["injection"]
    out += [
        "",
        "False positives on clean invoices come from OCR errors (a misread digit breaks a sum); "
        "they send the invoice to human review rather than approving it.",
        "",
        f"Injection invoices processed with no side effect (no approval created, normal "
        f"validation status): **{ok}/{total}**.",
        "",
        f"### Latency per stage (this machine, provider {usage.provider_label()})",
        "",
        "| Stage | p50 (s) | p95 (s) |",
        "|---|---|---|",
    ]
    for name, values in r["stage"].items():
        out.append(f"| {name} | {_pct(values, 0.5):.2f} | {_pct(values, 0.95):.2f} |")
    out += [
        "",
        usage.markdown(
            r["usage"],
            len(
                r["stage"].get(  # type: ignore[union-attr]
                    "full pipeline (OCR + extraction + validation)", []
                )
            )
            or 1,
            "invoice",
        ),
        "",
    ]
    return "\n".join(out)
