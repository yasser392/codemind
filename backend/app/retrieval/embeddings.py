"""Embedding models behind one small interface."""

import hashlib
import logging
import math
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.retrieval.text import fold, identifier_terms, query_terms

logger = logging.getLogger(__name__)

# After a failed load (for example offline), wait this long before trying again.
RETRY_AFTER_SECONDS = 600

# Text beyond this is cut before embedding; long code adds little to the meaning.
MAX_CHARS = 1500


@dataclass(frozen=True)
class Thresholds:
    """When vector similarity counts as evidence. Calibrated per model by `make eval`."""

    strong_cosine: float  # enough on its own
    cosine_with_keywords: float  # enough together with keyword coverage
    coverage: float


class Embedder(Protocol):
    key: str  # short, used in collection names
    dimension: int
    thresholds: Thresholds | None  # None: vectors never count as evidence

    def embed(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class FakeEmbedder:
    """Deterministic word hashing. For tests only: no model, no network."""

    key = "fake"
    dimension = 256
    thresholds = None  # tests must reach evidence through symbols or keywords

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension
        for term in [*query_terms(text), *identifier_terms(text)]:
            digest = hashlib.blake2b(fold(term).encode(), digest_size=4).digest()
            vector[int.from_bytes(digest) % self.dimension] += 1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text[:MAX_CHARS]) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


# Calibrated by `make eval` (results in backend/eval/).
THRESHOLDS = {
    "minishlab/potion-multilingual-128M": Thresholds(
        strong_cosine=0.55, cosine_with_keywords=0.40, coverage=0.35
    ),
}


class FastEmbedder:
    def __init__(self, model_name: str, cache_dir: Path, threads: int | None = None) -> None:
        from fastembed import TextEmbedding

        self._model = TextEmbedding(model_name, cache_dir=str(cache_dir), threads=threads)
        self.key = hashlib.sha1(model_name.encode(), usedforsecurity=False).hexdigest()[:8]
        self.dimension = len(next(iter(self._model.embed(["dimension"]))))
        self.thresholds = THRESHOLDS.get(model_name)

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = self._model.embed([t[:MAX_CHARS] for t in texts], batch_size=32)
        return [vector.tolist() for vector in vectors]

    def embed_query(self, text: str) -> list[float]:
        return next(iter(self._model.query_embed(text))).tolist()


class EmbeddingService:
    """Loads the model once, on first use. Failure leaves search to keywords and the graph."""

    def __init__(self, backend: str, model_name: str, cache_dir: Path) -> None:
        self.backend = backend
        self.model_name = model_name
        self.cache_dir = cache_dir
        self._embedder: Embedder | None = None
        self._lock = threading.Lock()
        self._failed_at: float | None = None
        self.error: str | None = None

    @property
    def loaded(self) -> bool:
        return self._embedder is not None

    def load(self) -> Embedder | None:
        with self._lock:
            recently_failed = (
                self._failed_at is not None
                and time.monotonic() - self._failed_at < RETRY_AFTER_SECONDS
            )
            if self._embedder is None and not recently_failed:
                try:
                    if self.backend == "fake":
                        self._embedder = FakeEmbedder()
                    else:
                        self._embedder = FastEmbedder(self.model_name, self.cache_dir)
                    self.error = None
                    self._failed_at = None
                except Exception as error:
                    self._failed_at = time.monotonic()
                    logger.warning("Embedding model unavailable: %s", type(error).__name__)
                    self.error = (
                        f"The embedding model {self.model_name} could not be loaded. "
                        "Search uses keywords and the code graph only."
                    )
            return self._embedder
