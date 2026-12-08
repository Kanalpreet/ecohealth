"""Local text embeddings (no hosted embedding API, no PyTorch).

FastEmbedEmbedder runs BAAI/bge-small-en-v1.5 through fastembed, which uses ONNX Runtime
and a quantised copy of the model (Qdrant/bge-small-en-v1.5-onnx-Q, about 67 MB on disk,
384 dimensions, MIT licence). It is downloaded ONCE into KNOWLEDGE_MODEL_CACHE_DIR and
loaded from there afterwards (local_files_only first, download only if missing).

HashingEmbedder is a deterministic stand-in for unit tests: no model, no download.
"""

import hashlib
import logging
import math
import os
import re
import threading
from pathlib import Path
from typing import Protocol

from app.ai.knowledge import config as cfg
from app.ai.knowledge.errors import KnowledgeModelUnavailable

logger = logging.getLogger(__name__)

# The Hugging Face client must not send usage telemetry (the download itself is needed once).
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")


class Embedder(Protocol):
    name: str

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class FastEmbedEmbedder:
    """bge-small-en-v1.5 via fastembed. The model loads lazily on first use (thread-safe)."""

    def __init__(self, model_name: str, cache_dir: Path, *, allow_download: bool = True, threads: int | None = 1):
        self.name = model_name
        self.cache_dir = cache_dir
        self.allow_download = allow_download
        self.threads = threads  # 1 thread keeps RAM and CPU low on a small (0.1 CPU) server
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is None:
                from fastembed import TextEmbedding  # heavy import, only when needed

                self.cache_dir.mkdir(parents=True, exist_ok=True)
                try:
                    self._model = TextEmbedding(
                        self.name, cache_dir=str(self.cache_dir), threads=self.threads, local_files_only=True
                    )
                except Exception:  # not in the cache yet (or an incomplete download)
                    if not self.allow_download:
                        raise KnowledgeModelUnavailable(
                            f"embedding model {self.name} is not in the model cache and downloads are off"
                        ) from None
                    logger.info("downloading embedding model %s (one time)", self.name)
                    try:
                        self._model = TextEmbedding(self.name, cache_dir=str(self.cache_dir), threads=self.threads)
                    except Exception as error:
                        raise KnowledgeModelUnavailable(
                            f"embedding model {self.name} could not be downloaded ({error.__class__.__name__})"
                        ) from None
        return self._model

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        model = self._load()
        return [vector.tolist() for vector in model.embed(texts, batch_size=16)]

    def embed_query(self, text: str) -> list[float]:
        model = self._load()
        return next(iter(model.embed([cfg.QUERY_INSTRUCTION + text]))).tolist()


_TOKEN = re.compile(r"[a-z0-9]+")


class HashingEmbedder:
    """Deterministic bag-of-words vectors (feature hashing). FOR TESTS ONLY.

    Texts that share words get similar vectors, which is enough to test filtering,
    thresholds and de-duplication without downloading a model.
    """

    def __init__(self, dim: int = 1024):  # 256 gave hash collisions on unrelated queries
        self.name = f"test-hashing-{dim}"
        self.dim = dim

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for token in _TOKEN.findall(text.lower()):
            h = int.from_bytes(hashlib.sha256(token.encode()).digest()[:4], "big")
            vec[h % self.dim] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)
