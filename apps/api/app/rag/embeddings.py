"""Embeddings: sentence-transformers when configured, a deterministic fake otherwise.

FakeEmbedding hashes word unigrams and bigrams (accents folded) into 1024 buckets and
L2-normalises: texts sharing words are close, so retrieval tests and demos run offline.
"""

import hashlib
import itertools
import math
import os
import re
import unicodedata
from functools import lru_cache
from typing import Protocol

from app.rag.models import EMBEDDING_DIM

_WORD = re.compile(r"\w+", re.UNICODE)


def fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower()).replace("đ", "d")
    return "".join(c for c in text if unicodedata.category(c) != "Mn")


class Embedder(Protocol):
    model_id: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class FakeEmbedding:
    model_id = "fake-hash-1024"

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._one(t) for t in texts]

    @staticmethod
    def _one(text: str) -> list[float]:
        words = _WORD.findall(fold(text))
        features = words + [f"{a}_{b}" for a, b in itertools.pairwise(words)]
        vector = [0.0] * EMBEDDING_DIM
        for feature in features:
            digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % EMBEDDING_DIM
            sign = 1.0 if digest[4] & 1 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]


class SentenceTransformerEmbedding:  # pragma: no cover - optional heavy dependency
    def __init__(self, model_id: str) -> None:
        from sentence_transformers import SentenceTransformer  # type: ignore[import-not-found]

        self.model_id = model_id
        self._model = SentenceTransformer(model_id)

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = self._model.encode(texts, normalize_embeddings=True)
        return [list(map(float, v)) for v in vectors]


@lru_cache
def get_embedder() -> Embedder:
    if os.environ.get("EMBEDDING_PROVIDER", "fake") == "sentence_transformers":
        return SentenceTransformerEmbedding(os.environ.get("EMBEDDING_MODEL", "BAAI/bge-m3"))
    return FakeEmbedding()
