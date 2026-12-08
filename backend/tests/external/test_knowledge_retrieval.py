"""Real embedding model + real index + the retrieval evaluation (go A2).

Run:  .\\.venv\\Scripts\\python.exe -m pytest -m external -k knowledge -v
Downloads BAAI/bge-small-en-v1.5 (ONNX, ~67 MB) once into KNOWLEDGE_MODEL_CACHE_DIR;
skipped when the model is not cached and cannot be downloaded. The index is built in a
temporary folder. Nothing is sent to any API.
"""

from pathlib import Path

import pytest

from app.ai.knowledge.cards import load_cards
from app.ai.knowledge.embeddings import FastEmbedEmbedder
from app.ai.knowledge.errors import KnowledgeModelUnavailable
from app.ai.knowledge.evaluation import default_search, evaluate, load_questions
from app.ai.knowledge.index import KnowledgeIndex
from app.ai.knowledge.retrieval import KnowledgeRetriever
from app.core.config import BACKEND_DIR, ConfigurationError, Settings, get_settings

pytestmark = pytest.mark.external

QUESTIONS = BACKEND_DIR / "knowledge" / "eval" / "questions.yaml"


def _settings_values() -> tuple[str, Path, float]:
    try:
        s = get_settings()
        return s.knowledge_embedding_model, s.knowledge_model_cache_dir, s.knowledge_min_score
    except ConfigurationError:  # no backend/.env: use the defaults
        f = Settings.model_fields
        return (f["knowledge_embedding_model"].default, (BACKEND_DIR / f["knowledge_model_cache_dir"].default).resolve(),
                f["knowledge_min_score"].default)


@pytest.fixture(scope="module")
def real_retriever(tmp_path_factory):
    model, cache_dir, min_score = _settings_values()
    embedder = FastEmbedEmbedder(model, cache_dir)
    try:
        embedder.embed_query("warm-up")
    except KnowledgeModelUnavailable as error:
        pytest.skip(f"embedding model unavailable: {error}")
    index = KnowledgeIndex(tmp_path_factory.mktemp("knowledge-index"))
    index.build(load_cards(BACKEND_DIR / "knowledge" / "cards"), embedder)
    return KnowledgeRetriever(index, embedder, min_score)


def test_real_index_answers_a_clear_question(real_retriever):
    results = real_retriever.search("what are the warning signs of heat stroke", topics=["heat"])
    assert results and results[0].score >= real_retriever.min_score
    assert "heat-stroke-emergency" in [r.card_id for r in results[:3]]


def test_unrelated_question_returns_nothing(real_retriever):
    assert real_retriever.search("how do I configure a Kubernetes ingress controller") == []


def test_retrieval_evaluation_meets_target(real_retriever):
    report = evaluate(load_questions(QUESTIONS), default_search(real_retriever))
    scores = report.overall.as_dict()
    print("\nretrieval eval:", scores, f"avg {report.avg_query_ms} ms", "misses:", report.misses)
    assert 30 <= scores["n"] <= 40
    assert scores["hit@3"] >= 0.80, report.misses
