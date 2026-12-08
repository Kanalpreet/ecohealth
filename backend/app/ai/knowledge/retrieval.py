"""search_health_knowledge(): find approved health passages for a question.

Fully local: the query is embedded on this machine and searched in the on-disk index.
Nothing is sent to any service. The model and index are loaded lazily, once per process,
behind a lock (thread-safe).

Rules:
- topics: keep cards tagged with ANY of the given topics (None = all topics);
- conditions: keep cards tagged with ANY of the given conditions OR "none" (a "none"
  card applies to everyone);
- results below KNOWLEDGE_MIN_SCORE are dropped; at most one result per card (its best
  chunk); an EMPTY list means nothing relevant was found (never a made-up result).
"""

import logging
import threading
from collections.abc import Sequence

from pydantic import BaseModel, Field

from app.ai.knowledge import config as cfg
from app.ai.knowledge.cards import load_cards
from app.ai.knowledge.embeddings import Embedder, FastEmbedEmbedder
from app.ai.knowledge.errors import KnowledgeIndexMissing
from app.ai.knowledge.index import KnowledgeIndex, knowledge_version

logger = logging.getLogger(__name__)


class KnowledgeResult(BaseModel):
    card_id: str
    source_id: str  # key of app.ai.fallback_config.SOURCES, for citations
    title: str
    publisher: str
    url: str | None
    year: int | None
    text: str
    score: float = Field(ge=-1.0, le=1.0)
    review_status: str


def build_where(topics: Sequence[str] | None, conditions: Sequence[str] | None) -> dict | None:
    """Chroma `where` filter for the topic and condition rules above."""
    for value in topics or ():
        if value not in cfg.TOPICS:
            raise ValueError(f"unknown topic: {value}")
    for value in conditions or ():
        if value not in cfg.CONDITIONS:
            raise ValueError(f"unknown condition: {value}")

    def any_of(flags: list[str]) -> dict:
        clauses = [{flag: True} for flag in flags]
        return clauses[0] if len(clauses) == 1 else {"$or": clauses}

    parts = []
    if topics:
        parts.append(any_of([f"topic_{t}" for t in sorted(set(topics))]))
    if conditions:
        parts.append(any_of([f"cond_{c}" for c in sorted(set(conditions) | {"none"})]))
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else {"$and": parts}


class KnowledgeRetriever:
    def __init__(self, index: KnowledgeIndex, embedder: Embedder, min_score: float):
        self.index = index
        self.embedder = embedder
        self.min_score = min_score

    def search(
        self,
        query: str,
        topics: Sequence[str] | None = None,
        conditions: Sequence[str] | None = None,
        k: int = cfg.DEFAULT_K,
    ) -> list[KnowledgeResult]:
        query = " ".join(query.split())[: cfg.MAX_QUERY_CHARS]
        if not query:
            return []
        k = max(1, min(k, cfg.MAX_K))
        where = build_where(topics, conditions)
        hits = self.index.query(self.embedder.embed_query(query), k * cfg.CANDIDATES_PER_RESULT, where)
        results: list[KnowledgeResult] = []
        seen: set[str] = set()
        for hit in sorted(hits, key=lambda h: h.score, reverse=True):
            if hit.score < self.min_score or hit.card_id in seen:
                continue
            seen.add(hit.card_id)
            m = hit.metadata
            results.append(KnowledgeResult(
                card_id=hit.card_id,
                source_id=m["source_id"],
                title=m["title"],
                publisher=m["publisher"],
                url=m["url"] or None,
                year=m["year"] or None,
                text=hit.text,
                score=round(hit.score, 4),
                review_status=m["review_status"],
            ))
            if len(results) == k:
                break
        return results


# ---- the process-wide retriever (lazy, built once, thread-safe) ----
_lock = threading.Lock()
_retriever: KnowledgeRetriever | None = None


def _from_settings() -> KnowledgeRetriever:
    from app.core.config import get_settings

    settings = get_settings()
    embedder = FastEmbedEmbedder(settings.knowledge_embedding_model, settings.knowledge_model_cache_dir)
    index = KnowledgeIndex(settings.knowledge_index_dir)
    stored = index.stored_version  # raises KnowledgeIndexMissing when there is no index
    if settings.knowledge_cards_dir.is_dir():
        current = knowledge_version(load_cards(settings.knowledge_cards_dir), embedder.name)
        if stored != current:
            if not settings.knowledge_auto_rebuild:
                logger.warning("knowledge index is out of date (stored %s, cards %s)", stored, current)
            else:
                logger.info("knowledge cards changed: rebuilding the index (%s -> %s)", stored, current)
                index.build(load_cards(settings.knowledge_cards_dir), embedder)
    return KnowledgeRetriever(index, embedder, settings.knowledge_min_score)


def get_retriever() -> KnowledgeRetriever:
    """The shared retriever. Raises KnowledgeIndexMissing if the index was never built."""
    global _retriever
    if _retriever is None:
        with _lock:
            if _retriever is None:
                _retriever = _from_settings()
    return _retriever


def set_retriever(retriever: KnowledgeRetriever | None) -> None:
    """Replace (or with None, reset) the shared retriever. For tests and the build script."""
    global _retriever
    with _lock:
        _retriever = retriever


def search_health_knowledge(
    query: str,
    topics: Sequence[str] | None = None,
    conditions: Sequence[str] | None = None,
    k: int = cfg.DEFAULT_K,
) -> list[KnowledgeResult]:
    """Top-k approved passages (one per card) for `query`; [] when nothing is relevant.

    Raises KnowledgeIndexMissing (a KnowledgeError) when the index is not built: the
    advice flow treats that as "use template advice".
    """
    return get_retriever().search(query, topics=topics, conditions=conditions, k=k)


__all__ = [
    "KnowledgeIndexMissing",
    "KnowledgeResult",
    "KnowledgeRetriever",
    "build_where",
    "get_retriever",
    "search_health_knowledge",
    "set_retriever",
]
