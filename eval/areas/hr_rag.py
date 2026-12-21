"""HR RAG: recall@5, MRR and citation validity on synthetic policies (spec 9)."""

import asyncio
import json
import tempfile
from pathlib import Path

from eval.generators import hr_docs


async def _evaluate(dataset: Path) -> dict[str, object]:
    from app.db.session import get_sessionmaker
    from app.llm.gateway import get_gateway
    from app.modules.hr import service
    from app.rag import service as rag
    from app.rag.chunking import parse

    async with get_sessionmaker()() as session:
        dept = await service.hr_department_id(session)
    for path in sorted((dataset / "docs").glob("*.md")):
        parsed = parse(path.name, path.read_bytes())
        title = parsed.text.splitlines()[0].lstrip("# ").strip()
        document = await rag.ingest(
            department_id=dept, title=title, topic=path.stem, source_key=path.name, parsed=parsed
        )
        await rag.activate(document.id)

    qa = json.loads((dataset / "qa.json").read_text(encoding="utf-8"))
    gateway = get_gateway()
    hits_at_5 = 0
    top1 = 0
    reciprocal = 0.0
    answered = 0
    valid_citation = 0
    misses: list[str] = []
    for item in qa:
        hits = await rag.retrieve(item["question"], dept, top_k=5)
        rank = next(
            (i for i, h in enumerate(hits, start=1) if item["gold_answer"] in h.content), None
        )
        if rank:
            hits_at_5 += 1
            top1 += rank == 1
            reciprocal += 1 / rank
        else:
            misses.append(item["question"])
        result = await rag.answer(item["question"], dept, gateway)
        if result.status == "answered":
            answered += 1
            cited_docs = {c["document_id"] for c in result.citations}
            gold_docs = {str(h.document_id) for h in hits if item["gold_answer"] in h.content}
            if cited_docs & gold_docs:
                valid_citation += 1
    n = len(qa)
    return {
        "questions": n,
        "recall_at_5": hits_at_5 / n,
        "mrr": reciprocal / n,
        "top1": top1 / n,
        "answered": answered,
        "citation_valid": valid_citation,
        "misses": misses,
    }


def run(seed: int) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        meta = hr_docs.write(seed, out)
        r = asyncio.run(_evaluate(out))
    answered = int(r["answered"])  # type: ignore[call-overload]
    valid = int(r["citation_valid"])  # type: ignore[call-overload]
    misses = "\n".join(f"- {q}" for q in r["misses"]) or "- (none)"  # type: ignore[attr-defined]
    return (
        "## HR RAG\n\n"
        f"Dataset: {meta['documents']} synthetic policy documents, {r['questions']} questions "
        f"with a gold source passage (`eval/generators/hr_docs.py`, seed {seed}). "
        "Half of the documents are near-duplicate distractors (an intern handbook with the "
        "same wording and different numbers). Retrieval: hybrid vector + keyword, RRF k=60, "
        "top 5. Caveat: questions are template-generated and reuse the source wording, so "
        "this is an easy set; it checks the pipeline, not robustness to paraphrase.\n\n"
        "| Metric | Value |\n|---|---|\n"
        f"| recall@5 | {r['recall_at_5']:.3f} |\n"
        f"| MRR | {r['mrr']:.3f} |\n"
        f"| gold passage ranked first | {r['top1']:.3f} |\n"
        f"| answered with a citation | {answered}/{r['questions']} |\n"
        f"| citation points at a gold passage (of answered) | {valid}/{answered} |\n\n"
        "Questions whose gold passage was not in the top 5:\n\n" + misses + "\n"
    )
