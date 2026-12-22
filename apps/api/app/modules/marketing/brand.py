"""Deterministic brand-rule engine (spec 7.1). Every violation has a stable code and the
character span it refers to, so the dashboard can highlight it."""

import re
import unicodedata
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

CONFIG = Path(__file__).resolve().parents[3] / "config" / "brand.yaml"

UNKNOWN_CHANNEL = "UNKNOWN_CHANNEL"
TOO_LONG = "TOO_LONG"
TOO_MANY_HASHTAGS = "TOO_MANY_HASHTAGS"
TOO_MANY_EMOJIS = "TOO_MANY_EMOJIS"
BANNED_PHRASE = "BANNED_PHRASE"
PRODUCT_CASING = "PRODUCT_CASING"
MISSING_DISCLAIMER = "MISSING_DISCLAIMER"
MISSING_FOOTER = "MISSING_FOOTER"

_HASHTAG = re.compile(r"(?<![\w&])#\w+", re.UNICODE)


@dataclass(frozen=True)
class Violation:
    code: str
    message: str
    start: int | None = None
    end: int | None = None


@lru_cache
def rules() -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    return loaded


def fold(text: str) -> str:
    """Lower-case, accent-free copy with the same length as ``text`` (position-preserving),
    so a match in the folded text maps back to the original span."""
    out = []
    for char in text:
        base = unicodedata.normalize("NFD", char.lower())
        plain = "".join(c for c in base if unicodedata.category(c) != "Mn")
        plain = plain.replace("đ", "d")
        out.append(plain[:1] if plain else char)
    return "".join(out)


def _is_emoji(char: str) -> bool:
    code = ord(char)
    return 0x1F300 <= code <= 0x1FAFF or 0x2600 <= code <= 0x27BF or 0x1F1E6 <= code <= 0x1F1FF


def validate(body: str, channel: str) -> list[Violation]:
    cfg = rules()
    text = unicodedata.normalize("NFC", body)
    folded = fold(text)
    found: list[Violation] = []
    channel_rules = cfg["channels"].get(channel)
    if channel_rules is None:
        return [Violation(UNKNOWN_CHANNEL, f"Kênh không hỗ trợ: {channel}")]

    max_chars = channel_rules.get("max_chars")
    if max_chars and len(text) > int(max_chars):
        found.append(
            Violation(
                TOO_LONG, f"Dài {len(text)} ký tự, tối đa {max_chars}.", int(max_chars), len(text)
            )
        )
    hashtags = list(_HASHTAG.finditer(text))
    limit = channel_rules.get("max_hashtags")
    if limit is not None and len(hashtags) > int(limit):
        extra = hashtags[int(limit)]
        found.append(
            Violation(
                TOO_MANY_HASHTAGS,
                f"{len(hashtags)} hashtag, tối đa {limit}.",
                extra.start(),
                hashtags[-1].end(),
            )
        )
    emojis = [i for i, c in enumerate(text) if _is_emoji(c)]
    limit = channel_rules.get("max_emojis")
    if limit is not None and len(emojis) > int(limit):
        found.append(
            Violation(
                TOO_MANY_EMOJIS,
                f"{len(emojis)} emoji, tối đa {limit}.",
                emojis[int(limit)],
                emojis[-1] + 1,
            )
        )

    for phrase in cfg.get("banned_phrases", []):
        needle = fold(phrase)
        for match in re.finditer(rf"(?<!\w){re.escape(needle)}(?!\w)", folded):
            found.append(
                Violation(BANNED_PHRASE, f"Cụm từ bị cấm: “{phrase}”.", match.start(), match.end())
            )

    for name in cfg.get("product_names", []):
        for match in re.finditer(rf"(?<!\w){re.escape(name.lower())}(?!\w)", text.lower()):
            written = text[match.start() : match.end()]
            if written != name:
                found.append(
                    Violation(
                        PRODUCT_CASING,
                        f"Viết đúng tên sản phẩm: {name}.",
                        match.start(),
                        match.end(),
                    )
                )

    disclaimer = cfg.get("required_disclaimers", {}).get("claim_pattern_matched")
    if disclaimer and fold(disclaimer) not in folded:
        for pattern in cfg.get("claim_patterns", []):
            claim = re.search(pattern, text)
            if claim:
                found.append(
                    Violation(
                        MISSING_DISCLAIMER,
                        f"Có tuyên bố số liệu; cần thêm: “{disclaimer}”.",
                        claim.start(),
                        claim.end(),
                    )
                )
                break

    footer = channel_rules.get("required_footer")
    if footer and fold(footer) not in folded:
        found.append(Violation(MISSING_FOOTER, f"Email cần dòng: “{footer}”."))
    return sorted(found, key=lambda v: (v.start if v.start is not None else 10**9, v.code))


def as_dicts(violations: list[Violation]) -> list[dict[str, Any]]:
    return [asdict(v) for v in violations]
