"""Three-way matching: line pairing against two baselines, planted errors, money at risk."""

import difflib
import time
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal

from eval.generators import procurement as gen

Pairing = list[int | None]


def _pair_exact(case: gen.Case) -> Pairing:
    names = [o[0].casefold() for o in case.order]
    return [
        names.index(i.description.casefold()) if i.description.casefold() in names else None
        for i in case.invoice
    ]


def _pair_difflib(case: gen.Case) -> Pairing:
    """The usual quick answer: best character-similarity ratio above a cut-off."""
    out: Pairing = []
    for item in case.invoice:
        ratios = [
            difflib.SequenceMatcher(None, item.description.casefold(), o[0].casefold()).ratio()
            for o in case.order
        ]
        best = max(range(len(ratios)), key=ratios.__getitem__)
        out.append(best if ratios[best] >= 0.5 else None)
    return out


def score(cases: list[gen.Case]) -> dict[str, object]:
    from app.modules.accounting import matching, procurement

    cfg = procurement.config()
    baselines: dict[str, Callable[[gen.Case], Pairing]] = {
        "exact name": _pair_exact,
        "difflib ratio": _pair_difflib,
    }
    no_price = replace(cfg, price_bonus=0.0)

    def pair_without_price(case: gen.Case) -> Pairing:
        order = [
            matching.OrderLine(str(i), d, Decimal(q), Decimal(p))
            for i, (d, q, p) in enumerate(case.order)
        ]
        billed = [
            matching.BilledLine(i.description, Decimal(i.quantity), Decimal(i.unit_price))
            for i in case.invoice
        ]
        return [
            None if m.order_line_id is None or m.candidates else int(m.order_line_id)
            for m in matching.pair(billed, order, {}, no_price)
        ]

    baselines["matcher without the price hint"] = pair_without_price
    lines = sum(len(c.invoice) for c in cases)
    correct = {
        name: sum(p == i.truth for c in cases for p, i in zip(f(c), c.invoice, strict=True))
        for name, f in baselines.items()
    }
    right = wrong = asked = missed = 0
    flags: dict[str, list[int]] = {}
    clean = clean_flagged = 0
    planted = caught = 0
    examples: list[str] = []
    started = time.perf_counter()
    for case in cases:
        order = [
            matching.OrderLine(str(i), d, Decimal(q), Decimal(p), None, Decimal(r))
            for i, ((d, q, p), r) in enumerate(zip(case.order, case.received, strict=True))
        ]
        result = matching.match(
            [
                matching.BilledLine(i.description, Decimal(i.quantity), Decimal(i.unit_price))
                for i in case.invoice
            ],
            order,
            cfg=cfg,
        )
        for m, item in zip(result.lines, case.invoice, strict=True):
            got = int(m.order_line_id) if m.order_line_id is not None else None
            if m.candidates:
                asked += 1
            elif got == item.truth:
                right += 1
            elif got is None:
                missed += 1
                examples.append(f"`{item.description}` not paired")
            else:
                wrong += 1
                examples.append(f"`{item.description}` paired with `{case.order[got][0]}`")
            for code in (
                matching.PO_PRICE_OVER,
                matching.PO_QTY_OVER_RECEIVED,
                matching.PO_ITEM_UNMATCHED,
            ):
                row = flags.setdefault(code, [0, 0, 0])
                predicted, expected = code in m.issues, code in item.errors
                row[0] += predicted and expected
                row[1] += predicted and not expected
                row[2] += expected and not predicted
            planted += item.overcharge
            if item.errors and m.issues:
                caught += item.overcharge
        if not any(i.errors for i in case.invoice):
            clean += 1
            clean_flagged += bool(result.flags)
    return {
        "cases": len(cases),
        "lines": lines,
        "baselines": correct,
        "right": right,
        "wrong": wrong,
        "asked": asked,
        "missed": missed,
        "flags": flags,
        "clean": clean,
        "clean_flagged": clean_flagged,
        "planted": planted,
        "caught": caught,
        "examples": list(dict.fromkeys(examples)),
        "ms": (time.perf_counter() - started) * 1000 / len(cases),
    }


def _section(title: str, r: dict) -> list[str]:  # type: ignore[type-arg]
    n = r["lines"]
    pct = lambda v: f"{v}/{n} ({v / n:.1%})"  # noqa: E731
    out = [
        f"### {title}: {r['cases']} invoices, {n} lines",
        "",
        "| Line pairing | Correct |",
        "|---|---|",
        *(f"| {name} | {pct(v)} |" for name, v in r["baselines"].items()),
        f"| **matcher, decided on its own** | {pct(r['right'])} |",
        "",
        f"Of the rest: {r['asked']} sent to a person as ambiguous, {r['missed']} reported as not "
        f"on the order although they were, **{r['wrong']} paired with the wrong line**.",
        "",
        "| Planted error | TP | FP | FN | Precision | Recall |",
        "|---|---|---|---|---|---|",
    ]
    for code, (tp, fp, fn) in sorted(r["flags"].items()):
        precision = f"{tp / (tp + fp):.2f}" if tp + fp else "n/a"
        recall = f"{tp / (tp + fn):.2f}" if tp + fn else "n/a"
        out.append(f"| {code} | {tp} | {fp} | {fn} | {precision} | {recall} |")
    out += [
        "",
        f"Correct invoices stopped by mistake: {r['clean_flagged']}/{r['clean']}. "
        f"Planted overcharge on flagged lines: {r['caught']:,} of {r['planted']:,} VND. "
        f"{r['ms']:.1f} ms per invoice.",
        "",
        "Mistakes: " + ("; ".join(r["examples"][:12]) or "none") + ".",
        "",
    ]
    return out


def run(seed: int) -> str:
    return "\n".join(
        [
            "## Three-way matching",
            "",
            f"Synthetic orders, receipts and invoices (`eval/generators/procurement.py`, seed "
            f"{seed}). It measures the matcher on already extracted lines, without OCR or a model. "
            "The held-out catalogue was written before the first run and never used to change the "
            "matcher; the same author wrote both, so real supplier names will be harder.",
            "",
            *_section("Held-out catalogue", score(gen.build(150, seed, gen.HELD_OUT))),
            *_section("Development catalogue", score(gen.build(150, seed, gen.DEV))),
        ]
    )
