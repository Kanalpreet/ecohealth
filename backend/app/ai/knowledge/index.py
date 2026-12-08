"""The vector index: a ChromaDB persistent collection on local disk (never in Supabase).

The index stores one record per chunk: the embedding, the chunk text and the card
metadata. Topics and conditions are stored as boolean flags (topic_heat, cond_asthma, ...)
so they can be filtered with simple, exact `where` clauses.

The collection metadata holds the KNOWLEDGE VERSION: a hash of every card file, the
embedding model name and the chunk settings. If any of them changes, the version changes
and the index is rebuilt (by the build script, or automatically on first use).
"""

import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.ai.knowledge import config as cfg
from app.ai.knowledge.cards import KnowledgeCard
from app.ai.knowledge.chunking import Chunk, chunk_cards
from app.ai.knowledge.embeddings import Embedder
from app.ai.knowledge.errors import KnowledgeIndexMissing

# ChromaDB sends anonymous usage telemetry by default: switch it off before import, and
# again in the client Settings below.
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")

_CHROMA_FILE = "chroma.sqlite3"
_clients_lock = threading.Lock()


def knowledge_version(cards: list[KnowledgeCard], model_name: str) -> str:
    """Hash of all card contents + model + chunk settings + index layout (16 hex chars)."""
    payload = {
        "schema": cfg.INDEX_SCHEMA_VERSION,
        "model": model_name,
        "chunking": [cfg.TOKENS_PER_WORD, cfg.CHUNK_MAX_TOKENS, cfg.CHUNK_TARGET_TOKENS, cfg.CHUNK_OVERLAP_TOKENS],
        "query_instruction": cfg.QUERY_INSTRUCTION,
        "cards": [card.model_dump(mode="json") for card in sorted(cards, key=lambda c: c.id)],
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(raw).hexdigest()[:16]


def _client(index_dir: Path):
    import chromadb
    from chromadb.config import Settings as ChromaSettings

    with _clients_lock:  # chromadb caches one system per path; create it under a lock
        return chromadb.PersistentClient(
            path=str(index_dir), settings=ChromaSettings(anonymized_telemetry=False, allow_reset=False)
        )


def index_exists(index_dir: Path) -> bool:
    return (index_dir / _CHROMA_FILE).is_file()


def _metadata(card: KnowledgeCard, chunk: Chunk) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "card_id": card.id,
        "source_id": card.source_id,
        "title": card.title,
        "publisher": card.publisher,
        "url": card.url or "",
        "year": card.year or 0,
        "review_status": card.review_status,
        "card_version": card.card_version,
        "chunk_index": chunk.index,
    }
    meta.update({f"topic_{t}": t in card.topics for t in cfg.TOPICS})
    meta.update({f"cond_{c}": c in card.conditions for c in cfg.CONDITIONS})
    return meta


@dataclass(frozen=True)
class BuildReport:
    version: str
    cards: int
    chunks: int
    seconds: float


@dataclass(frozen=True)
class Hit:
    card_id: str
    text: str
    score: float  # cosine similarity, 1 = identical direction
    metadata: dict[str, Any]


class KnowledgeIndex:
    """Open (or build) the index in `index_dir`. Thread-safe for concurrent queries."""

    def __init__(self, index_dir: Path):
        self.index_dir = index_dir
        self._lock = threading.RLock()
        self._collection = None

    # ---- building ----
    def build(self, cards: list[KnowledgeCard], embedder: Embedder) -> BuildReport:
        """(Re)build from scratch: drop the old collection, embed all chunks, store the version."""
        start = time.perf_counter()
        by_id = {c.id: c for c in cards}
        chunks = chunk_cards(cards)
        version = knowledge_version(cards, embedder.name)
        embeddings = embedder.embed_documents([c.embed_text for c in chunks])
        with self._lock:
            self.index_dir.mkdir(parents=True, exist_ok=True)
            client = _client(self.index_dir)
            if any(c.name == cfg.COLLECTION_NAME for c in client.list_collections()):
                client.delete_collection(cfg.COLLECTION_NAME)
            collection = client.create_collection(
                cfg.COLLECTION_NAME,
                configuration={"hnsw": {"space": "cosine"}},
                metadata={
                    "knowledge_version": version,
                    "embedding_model": embedder.name,
                    "cards": len(cards),
                    "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
                },
                embedding_function=None,  # we always pass our own vectors
            )
            collection.add(
                ids=[c.chunk_id for c in chunks],
                embeddings=embeddings,
                documents=[c.text for c in chunks],
                metadatas=[_metadata(by_id[c.card_id], c) for c in chunks],
            )
            self._collection = collection
        return BuildReport(version, len(cards), len(chunks), time.perf_counter() - start)

    # ---- reading ----
    def _open(self):
        if self._collection is not None:
            return self._collection
        with self._lock:
            if self._collection is None:
                if not index_exists(self.index_dir):
                    raise KnowledgeIndexMissing()
                client = _client(self.index_dir)
                if not any(c.name == cfg.COLLECTION_NAME for c in client.list_collections()):
                    raise KnowledgeIndexMissing()
                self._collection = client.get_collection(cfg.COLLECTION_NAME, embedding_function=None)
        return self._collection

    @property
    def stored_version(self) -> str | None:
        return (self._open().metadata or {}).get("knowledge_version")

    @property
    def embedding_model(self) -> str | None:
        return (self._open().metadata or {}).get("embedding_model")

    def count(self) -> int:
        return self._open().count()

    def query(self, embedding: list[float], n_results: int, where: dict | None) -> list[Hit]:
        collection = self._open()
        with self._lock:
            n = min(n_results, collection.count())
            if n <= 0:
                return []
            result = collection.query(
                query_embeddings=[embedding],
                n_results=n,
                where=where,
                include=["documents", "metadatas", "distances"],
            )
        hits = []
        for text, meta, distance in zip(
            result["documents"][0], result["metadatas"][0], result["distances"][0], strict=True
        ):
            hits.append(Hit(meta["card_id"], text, 1.0 - float(distance), dict(meta)))
        return hits


def all_chunks(index: KnowledgeIndex) -> list[tuple[str, str, dict[str, Any]]]:
    """Every stored chunk as (chunk id, text, metadata): the BM25 keyword index is built from these."""
    collection = index._open()
    with index._lock:
        got = collection.get(include=["documents", "metadatas"])
    return [(i, t, dict(m)) for i, t, m in zip(got["ids"], got["documents"], got["metadatas"], strict=True)]
