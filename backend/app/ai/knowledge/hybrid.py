"""Hybrid retrieval (Phase 2): BM25 keyword search + the vector search, fused with
reciprocal rank fusion (RRF).

Why: the vector model finds passages with the same meaning; BM25 finds passages that
share rare exact words ("COPD", "PM2.5", "AMS"). RRF combines the two ranked lists
without comparing their scores: each chunk gets sum(1 / (RRF_K + rank)) over both lists.

The A2 rules still hold: the same topic/condition filters, at most one result per card,
and a chunk whose cosine similarity is below KNOWLEDGE_MIN_SCORE is never returned
(BM25 can promote a relevant chunk, never let an irrelevant one through).
"""

import re
import threading
from collections.abc import Sequence

from rank_bm25 import BM25Okapi

from app.ai.knowledge import config as cfg
from app.ai.knowledge.index import all_chunks
from app.ai.knowledge.retrieval import KnowledgeResult, KnowledgeRetriever, build_where, get_retriever

RRF_K = 60
_WORD_RE = re.compile(r"[a-z0-9.]+")
_STOP = frozenset("a an and are as at be by for from has have in is it of on or the to with what which who how".split())


def tokenize(text: str) -> list[str]:
    return [w.strip(".") for w in _WORD_RE.findall(text.lower()) if w.strip(".") and w.strip(".") not in _STOP]


def _passes(meta: dict, topics: Sequence[str] | None, conditions: Sequence[str] | None) -> bool:
    """The same rules as build_where(): any topic; any condition or 'none'."""
    if topics and not any(meta.get(f"topic_{t}") for t in topics):
        return False
    if conditions and not any(meta.get(f"cond_{c}") for c in {*conditions, "none"}):
        return False
    return True


class HybridRetriever:
    def __init__(self, vector: KnowledgeRetriever):
        self.vector = vector
        self.chunks = all_chunks(vector.index)
        self.bm25 = BM25Okapi([tokenize(f"{m['title']} {t}") for _, t, m in self.chunks])

    def search(
        self, query: str, topics: Sequence[str] | None = None, conditions: Sequence[str] | None = None,
        k: int = cfg.DEFAULT_K,
    ) -> list[KnowledgeResult]:
        query = " ".join(query.split())[: cfg.MAX_QUERY_CHARS]
        if not query:
            return []
        k = max(1, min(k, cfg.MAX_K))
        where = build_where(topics, conditions)  # validates the values
        # Vector ranks over every chunk that passes the filters (the corpus is small).
        hits = self.vector.index.query(self.vector.embedder.embed_query(query), len(self.chunks), where)
        cosine = {(h.card_id, h.metadata.get("chunk_index")): h for h in hits}
        vector_rank = {key: r for r, key in enumerate(sorted(cosine, key=lambda x: cosine[x].score, reverse=True), 1)}
        # BM25 ranks over the same filtered chunks (only chunks that share a word).
        scores = self.bm25.get_scores(tokenize(query))
        keyed = [
            ((m["card_id"], m.get("chunk_index")), s) for (_, _, m), s in zip(self.chunks, scores, strict=True)
            if s > 0 and _passes(m, topics, conditions)
        ]
        bm25_rank = {key: r for r, (key, _) in enumerate(sorted(keyed, key=lambda x: x[1], reverse=True), 1)}
        fused = {
            key: 1 / (RRF_K + vector_rank[key]) + (1 / (RRF_K + bm25_rank[key]) if key in bm25_rank else 0.0)
            for key in vector_rank
        }
        results: list[KnowledgeResult] = []
        seen: set[str] = set()
        for key in sorted(fused, key=lambda x: fused[x], reverse=True):
            hit = cosine[key]
            if hit.score < self.vector.min_score or hit.card_id in seen:
                continue  # the A2 relevance threshold still applies
            seen.add(hit.card_id)
            m = hit.metadata
            results.append(KnowledgeResult(
                card_id=hit.card_id, source_id=m["source_id"], title=m["title"], publisher=m["publisher"],
                url=m["url"] or None, year=m["year"] or None, text=hit.text, score=round(hit.score, 4),
                review_status=m["review_status"],
            ))
            if len(results) == k:
                break
        return results


_lock = threading.Lock()
_hybrid: HybridRetriever | None = None


def get_hybrid_retriever() -> HybridRetriever:
    """Shared, built once per process. Raises KnowledgeIndexMissing like get_retriever()."""
    global _hybrid
    if _hybrid is None:
        vector = get_retriever()
        with _lock:
            if _hybrid is None:
                _hybrid = HybridRetriever(vector)
    return _hybrid
