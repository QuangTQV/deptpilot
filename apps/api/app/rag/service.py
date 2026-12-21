"""Ingestion, hybrid retrieval (vector + keyword, RRF k=60), cited answers, conflicts."""

import re
import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import func, select, text, update

from app.agent.untrusted import UNTRUSTED_RULE, wrap
from app.core import audit
from app.db.session import get_sessionmaker
from app.llm.gateway import LLMGateway
from app.llm.types import Block, ChatRequest, Message
from app.rag.chunking import ParsedDocument, chunk
from app.rag.embeddings import fold, get_embedder
from app.rag.models import Chunk, Document, ReviewItem

RRF_K = 60
CANDIDATES = 30
TOP_K = 5
NOT_FOUND = "Không tìm thấy thông tin này trong tài liệu."
CONFLICT_NOTICE = (
    "Các tài liệu hiện hành đang mâu thuẫn về nội dung này; bộ phận phụ trách đã được "
    "báo để xác minh. Vui lòng chờ kết luận chính thức."
)


def rrf(rankings: list[list[uuid.UUID]], k: int = RRF_K) -> list[tuple[uuid.UUID, float]]:
    """Reciprocal Rank Fusion: score(d) = Σ 1 / (k + rank), ranks start at 1."""
    scores: dict[uuid.UUID, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: (-kv[1], str(kv[0])))


@dataclass
class Hit:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    title: str
    section: str
    content: str
    status: str
    score: float


async def ingest(
    *,
    department_id: uuid.UUID,
    title: str,
    topic: str,
    source_key: str,
    parsed: ParsedDocument,
    effective_from: date | None = None,
    actor_id: uuid.UUID | None = None,
) -> Document:
    """Store a document as ``draft`` with its chunks; activation is a separate step."""
    drafts = chunk(parsed.text, {"title": title})
    embeddings = get_embedder().embed([d.content for d in drafts]) if drafts else []
    async with get_sessionmaker()() as session, session.begin():
        version = (
            await session.scalar(
                select(func.coalesce(func.max(Document.version), 0)).where(
                    Document.department_id == department_id, Document.source_key == source_key
                )
            )
            or 0
        ) + 1
        document = Document(
            department_id=department_id,
            title=title,
            topic=topic,
            source_key=source_key,
            version=version,
            effective_from=effective_from,
            facts=parsed.facts,
        )
        session.add(document)
        await session.flush()
        for draft, vector in zip(drafts, embeddings, strict=True):
            session.add(
                Chunk(
                    document_id=document.id,
                    department_id=department_id,
                    ordinal=draft.ordinal,
                    content=draft.content,
                    metadata_=draft.metadata,
                    embedding=vector,
                    tsv=func.to_tsvector("simple", fold(draft.content)),
                )
            )
    await audit.record(
        "document.ingest",
        actor_id=actor_id,
        resource_type="document",
        resource_id=str(document.id),
        decision="allow",
        details={"chunks": len(drafts), "version": version},
    )
    return document


async def activate(document_id: uuid.UUID, actor_id: uuid.UUID | None = None) -> list[str]:
    """Make a document active; older versions of the same source are superseded. If an active
    document of the same topic states a different value for the same fact, both go to
    ``conflict_review`` and a review item is opened (spec 4.9). Returns conflicting keys."""
    async with get_sessionmaker()() as session, session.begin():
        document = await session.get(Document, document_id)
        if document is None:
            raise LookupError("document not found")
        await session.execute(
            update(Document)
            .where(
                Document.department_id == document.department_id,
                Document.source_key == document.source_key,
                Document.id != document.id,
                Document.status.in_(["active", "conflict_review"]),
            )
            .values(status="superseded")
        )
        others = (
            await session.scalars(
                select(Document).where(
                    Document.department_id == document.department_id,
                    Document.topic == document.topic,
                    Document.id != document.id,
                    Document.status.in_(["active", "conflict_review"]),
                )
            )
        ).all()
        conflicts: dict[str, list[dict[str, Any]]] = {}
        involved: set[uuid.UUID] = set()
        for other in others:
            for key, value in document.facts.items():
                if key in other.facts and other.facts[key] != value:
                    conflicts.setdefault(key, []).append(
                        {"document_id": str(other.id), "value": other.facts[key]}
                    )
                    involved.add(other.id)
        if conflicts:
            document.status = "conflict_review"
            await session.execute(
                update(Document).where(Document.id.in_(involved)).values(status="conflict_review")
            )
            session.add(
                ReviewItem(
                    department_id=document.department_id,
                    kind="document_conflict",
                    details={
                        "topic": document.topic,
                        "document_id": str(document.id),
                        "conflicts": {
                            k: [{"document_id": str(document.id), "value": document.facts[k]}, *v]
                            for k, v in conflicts.items()
                        },
                    },
                )
            )
        else:
            document.status = "active"
    await audit.record(
        "document.activate",
        actor_id=actor_id,
        resource_type="document",
        resource_id=str(document_id),
        decision="conflict_review" if conflicts else "active",
        details={"conflicting_keys": sorted(conflicts)},
    )
    return sorted(conflicts)


async def retrieve(
    query: str, department_id: uuid.UUID, *, top_k: int = TOP_K, today: date | None = None
) -> list[Hit]:
    """Department and status filters are part of the SQL, not applied afterwards."""
    today = today or date.today()
    vector = get_embedder().embed([query])[0]
    allowed = (
        "d.department_id = :dept AND d.status IN ('active','conflict_review') "
        "AND (d.effective_from IS NULL OR d.effective_from <= :today) "
        "AND (d.effective_to IS NULL OR d.effective_to >= :today)"
    )
    params: dict[str, Any] = {"dept": department_id, "today": today, "n": CANDIDATES}
    async with get_sessionmaker()() as session:
        vector_ids = list(
            await session.scalars(
                text(
                    f"SELECT c.id FROM chunks c JOIN documents d ON d.id = c.document_id "  # noqa: S608
                    f"WHERE {allowed} ORDER BY c.embedding <=> CAST(:v AS vector) LIMIT :n"
                ),
                {**params, "v": str(vector)},
            )
        )
        keyword_ids = list(
            await session.scalars(
                text(
                    f"SELECT c.id FROM chunks c JOIN documents d ON d.id = c.document_id "  # noqa: S608
                    f"WHERE {allowed} AND c.tsv @@ plainto_tsquery('simple', :q) "
                    "ORDER BY ts_rank(c.tsv, plainto_tsquery('simple', :q)) DESC LIMIT :n"
                ),
                {**params, "q": fold(query)},
            )
        )
        fused = rrf([vector_ids, keyword_ids])[:top_k]
        if not fused:
            return []
        rows = (
            await session.execute(
                select(Chunk, Document)
                .join(Document, Document.id == Chunk.document_id)
                .where(Chunk.id.in_([cid for cid, _ in fused]))
            )
        ).all()
    by_id = {c.id: (c, d) for c, d in rows}
    hits = []
    for chunk_id, score in fused:
        c, d = by_id[chunk_id]
        hits.append(
            Hit(
                c.id, d.id, d.title, str(c.metadata_.get("section", "")), c.content, d.status, score
            )
        )
    return hits


_CITE = re.compile(r"\[C(\d+)\]")


@dataclass
class Answer:
    text: str
    citations: list[dict[str, str]] = field(default_factory=list)
    status: str = "answered"  # answered | not_found | conflict


def verify_citations(raw: str, hits: list[Hit]) -> Answer:
    """Keep the answer only if it cites at least one retrieved chunk and nothing else."""
    cited = [int(n) for n in _CITE.findall(raw)]
    if not cited or any(n < 1 or n > len(hits) for n in cited):
        return Answer(NOT_FOUND, status="not_found")
    used = [hits[n - 1] for n in dict.fromkeys(cited)]
    if any(h.status == "conflict_review" for h in used):
        return Answer(CONFLICT_NOTICE, status="conflict")
    citations = [
        {
            "ref": f"C{hits.index(h) + 1}",
            "document_id": str(h.document_id),
            "title": h.title,
            "section": h.section,
        }
        for h in used
    ]
    return Answer(raw.strip(), citations)


async def answer(question: str, department_id: uuid.UUID, gateway: LLMGateway) -> Answer:
    hits = await retrieve(question, department_id)
    if not hits:
        return Answer(NOT_FOUND, status="not_found")
    numbered = "\n\n".join(
        wrap(f"doc:{h.document_id}", f"[C{i}] {h.title} — {h.section}\n{h.content}")
        for i, h in enumerate(hits, start=1)
    )
    prompt = (
        "Answer the question using only the numbered passages. Cite every claim with its "
        "passage number like [C1]. If the passages do not contain the answer, reply exactly "
        f"'{NOT_FOUND}'. {UNTRUSTED_RULE}\n\nQuestion: {question}\n\nPassages:\n{numbered}"
    )
    response = await gateway.chat(
        "rag_answer", ChatRequest(messages=[Message("user", [Block(type="text", text=prompt)])])
    )
    raw = "".join(b.text or "" for b in response.content if b.type == "text")
    return verify_citations(raw, hits)
