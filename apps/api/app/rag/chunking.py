"""Parsing and structure-aware chunking (spec 4.9).

Split on headings, then paragraphs; pack paragraphs up to ~400 tokens (≈ words × 1.3)
and carry ~12% overlap (the tail of the previous chunk) into the next chunk of the same
section. Each chunk records its heading path for citations.
"""

import io
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

import yaml

TARGET_TOKENS = 400
OVERLAP_RATIO = 0.12
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")


@dataclass
class ParsedDocument:
    text: str
    facts: dict[str, Any] = field(default_factory=dict)


@dataclass
class ChunkDraft:
    ordinal: int
    content: str
    metadata: dict[str, Any]


def tokens(text: str) -> int:
    return int(len(text.split()) * 1.3) + 1


def parse(filename: str, data: bytes) -> ParsedDocument:
    name = filename.lower()
    if name.endswith(".pdf"):
        import pymupdf

        with pymupdf.open(stream=data, filetype="pdf") as pdf:  # type: ignore[no-untyped-call]
            pages = [f"## Trang {i + 1}\n\n{page.get_text()}" for i, page in enumerate(pdf)]
        return ParsedDocument(clean("\n\n".join(pages)))
    if name.endswith(".docx"):
        import docx

        document = docx.Document(io.BytesIO(data))
        lines = []
        for p in document.paragraphs:
            level = p.style.name.removeprefix("Heading ") if p.style and p.style.name else ""
            lines.append(("#" * int(level) + " " if level.isdigit() else "") + p.text)
        return ParsedDocument(clean("\n\n".join(lines)))
    return parse_markdown(data.decode("utf-8"))


def parse_markdown(text: str) -> ParsedDocument:
    facts: dict[str, Any] = {}
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end != -1:
            loaded = yaml.safe_load(text[4:end]) or {}
            # Facts live under ``facts:``; other front-matter keys (title, owner) are not facts.
            if isinstance(loaded, dict) and isinstance(loaded.get("facts"), dict):
                facts = loaded["facts"]
            text = text[end + 4 :]
    return ParsedDocument(clean(text), facts)


def clean(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _sections(text: str) -> list[tuple[list[str], list[str]]]:
    sections: list[tuple[list[str], list[str]]] = []
    path: list[str] = []
    paragraphs: list[str] = []
    for block in text.split("\n\n"):
        block = block.strip()
        if not block:
            continue
        match = _HEADING.match(block.splitlines()[0])
        if match:
            if paragraphs:
                sections.append((list(path), paragraphs))
                paragraphs = []
            level = len(match.group(1))
            path = [*path[: level - 1], match.group(2).strip()]
            rest = "\n".join(block.splitlines()[1:]).strip()
            if rest:
                paragraphs.append(rest)
        else:
            paragraphs.append(block)
    if paragraphs:
        sections.append((list(path), paragraphs))
    return sections


def chunk(text: str, base_metadata: dict[str, Any] | None = None) -> list[ChunkDraft]:
    drafts: list[ChunkDraft] = []
    for path, paragraphs in _sections(text):
        current: list[str] = []
        for paragraph in paragraphs:
            if current and tokens(" ".join([*current, paragraph])) > TARGET_TOKENS:
                drafts.append(_draft(len(drafts), path, current, base_metadata))
                tail_words = " ".join(current).split()
                keep = max(1, int(len(tail_words) * OVERLAP_RATIO))
                current = [" ".join(tail_words[-keep:])]
            current.append(paragraph)
        if current:
            drafts.append(_draft(len(drafts), path, current, base_metadata))
    return drafts


def _draft(
    ordinal: int, path: list[str], paragraphs: list[str], base: dict[str, Any] | None
) -> ChunkDraft:
    heading = " > ".join(path)
    body = "\n\n".join(paragraphs)
    content = f"{heading}\n\n{body}" if heading else body
    return ChunkDraft(ordinal, content, {**(base or {}), "section": heading})
