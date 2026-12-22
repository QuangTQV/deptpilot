"""Invoice extraction with a real model, without a database: OCR text alone against OCR text plus
the page image, on the same 60 invoices as ``make eval``.

Made for a borrowed GPU (``eval/kaggle/``). Any OpenAI-compatible server works:

    LLM_PROVIDER_CHAIN=local LOCAL_LLM_BASE_URL=http://127.0.0.1:11434/v1 \\
    LOCAL_LLM_MODEL=qwen2.5vl:7b python eval/extraction_bench.py --out eval/reports/kaggle
"""

import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "apps" / "api"), str(ROOT)]


def _read(path: str) -> tuple[str, list[bytes]]:
    from app.modules.accounting import ocr

    result = ocr.extract_text(path, Path(path).read_bytes())
    return result.text, result.images


async def _mode(
    truths: list[dict[str, Any]],
    read: list[tuple[str, list[bytes]]],
    vision: bool,
    concurrency: int,
) -> dict[str, Any]:
    from app.llm.gateway import get_gateway
    from app.modules.accounting import extraction
    from eval.areas.invoices import FIELDS, _value

    gateway = get_gateway()
    gate = asyncio.Semaphore(concurrency)

    async def one(truth: dict[str, Any], text: str, images: list[bytes]) -> dict[str, Any]:
        async with gate:
            started = time.perf_counter()
            try:
                raw = await extraction.extract(text, gateway, images if vision else ())
                got, error = extraction.as_json(extraction.normalise(raw)), None
            except Exception as exc:  # counted as a wrong invoice, reported by type
                got, error = {}, type(exc).__name__
            seconds = time.perf_counter() - started
        wrong = [f for f in FIELDS if _value(truth, f) != _value(got, f)]
        return {
            "id": truth["id"],
            "variant": truth["variant"],
            "layout": truth.get("layout", "classic"),
            "wrong": wrong,
            "error": error,
            "seconds": round(seconds, 2),
        }

    rows = await asyncio.gather(*(one(t, *r) for t, r in zip(truths, read, strict=True)))
    return {"vision": vision, "rows": rows}


def _report(results: list[dict[str, Any]], model: str, seed: int) -> str:
    from eval.areas.invoices import FIELDS
    from eval.generators import invoices as gen

    names = ["OCR text + page image" if r["vision"] else "OCR text only" for r in results]
    layouts = list(dict.fromkeys(x["layout"] for x in results[0]["rows"]))
    out = [
        "# Invoice extraction: OCR text against OCR text + image",
        "",
        f"Model `{model}`, {len(results[0]['rows'])} synthetic invoices, seed {seed}, layouts "
        f"{', '.join(layouts)} (`eval/extraction_bench.py`). The same invoices are rendered in "
        "every layout. One run, temperature 0.",
        "",
        "| Whole invoice correct | " + " | ".join(names) + " |",
        "|---|" + "---|" * len(names),
    ]
    for variant in [*gen.VARIANTS, "all"]:
        cells = []
        for r in results:
            rows = [x for x in r["rows"] if variant in ("all", x["variant"])]
            cells.append(f"{sum(not x['wrong'] for x in rows)}/{len(rows)}")
        out.append(f"| {variant} | " + " | ".join(cells) + " |")
    if len(layouts) > 1:
        out += ["", "| Whole invoice correct, by layout | " + " | ".join(names) + " |"]
        out.append("|---|" + "---|" * len(names))
        for layout in layouts:
            for variant in gen.VARIANTS:
                cells = []
                for r in results:
                    rows = [
                        x for x in r["rows"] if (x["layout"], x["variant"]) == (layout, variant)
                    ]
                    cells.append(f"{sum(not x['wrong'] for x in rows)}/{len(rows)}")
                out.append(f"| {layout} · {variant} | " + " | ".join(cells) + " |")
    out += ["", "| Field errors | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    for name in FIELDS:
        cells = [str(sum(name in x["wrong"] for x in r["rows"])) for r in results]
        out.append(f"| {name} | " + " | ".join(cells) + " |")
    out.append("")
    for label, r in zip(names, results, strict=True):
        failed = [x for x in r["rows"] if x["error"]]
        times = sorted(x["seconds"] for x in r["rows"])
        out.append(
            f"- {label}: {len(failed)} failed calls, median {times[len(times) // 2]:.1f} s "
            "per invoice (requests ran in parallel)"
        )
    return "\n".join(out) + "\n"


async def _all_modes(
    truths: list[dict[str, Any]], read: list[tuple[str, list[bytes]]], concurrency: int
) -> list[dict[str, Any]]:
    return [await _mode(truths, read, vision, concurrency) for vision in (False, True)]


def main() -> int:
    from eval.generators import invoices as gen

    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=60)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument(
        "--layouts", default="classic", help=f"comma separated, from {','.join(gen.LAYOUTS)}"
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    os.environ.setdefault("LLM_PROVIDER_CHAIN", "fake")
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")  # one Tesseract thread per worker process

    with tempfile.TemporaryDirectory() as tmp:
        layouts = [x for x in args.layouts.split(",") if x]
        if unknown := set(layouts) - set(gen.LAYOUTS):
            parser.error(f"unknown layout(s): {', '.join(sorted(unknown))}")
        gen.write(args.n, args.seed, Path(tmp), layouts=layouts)
        truths = json.loads((Path(tmp) / "truth.json").read_text(encoding="utf-8"))
        with ProcessPoolExecutor(max_workers=max(1, (os.cpu_count() or 2) - 1)) as pool:
            read = list(pool.map(_read, [f"{tmp}/{t['id']}.pdf" for t in truths]))
    print(f"read {len(read)} invoices", flush=True)
    results = asyncio.run(_all_modes(truths, read, args.concurrency))
    chain = os.environ["LLM_PROVIDER_CHAIN"]
    model = "fake" if chain == "fake" else os.environ.get("LOCAL_LLM_MODEL", chain)
    args.out.mkdir(parents=True, exist_ok=True)
    report = _report(results, model, args.seed)
    (args.out / "extraction.md").write_text(report, encoding="utf-8")
    (args.out / "extraction.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
