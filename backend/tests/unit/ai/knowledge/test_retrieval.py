"""Index + retrieval with a fake embedder: filters, threshold, de-dup, empty results, errors."""

import pytest

from app.ai.knowledge import retrieval
from app.ai.knowledge.embeddings import HashingEmbedder
from app.ai.knowledge.errors import KnowledgeIndexMissing
from app.ai.knowledge.index import KnowledgeIndex, index_exists, knowledge_version
from app.ai.knowledge.retrieval import KnowledgeRetriever, build_where, search_health_knowledge, set_retriever
from tests.unit.ai.helpers import make_settings
from tests.unit.ai.knowledge.helpers import CORPUS, LONG_BODY, card_text, make_card, test_retriever, write_cards

pytestmark = pytest.mark.unit


@pytest.fixture
def retriever(tmp_path):
    return test_retriever(tmp_path / "index")


@pytest.fixture(autouse=True)
def reset_shared_retriever():
    set_retriever(None)
    yield
    set_retriever(None)


def ids(results):
    return [r.card_id for r in results]


def test_build_stores_version_and_chunks(tmp_path):
    r = test_retriever(tmp_path / "index")
    assert index_exists(tmp_path / "index")
    assert r.index.count() == len(CORPUS)
    assert r.index.stored_version == knowledge_version(CORPUS, HashingEmbedder().name)
    assert r.index.embedding_model == HashingEmbedder().name


def test_best_match_comes_first_with_metadata(retriever):
    [first, *_] = retriever.search("smog asthma inhaler AQI")
    assert first.card_id == "smog-asthma"
    assert first.source_id == "who_heat" and first.publisher == "Test Publisher" and first.year == 2021
    assert first.url is None and first.review_status == "needs_medical_review"
    assert "inhaler" in first.text and 0 < first.score <= 1


def test_topic_filter(retriever):
    results = retriever.search("smog asthma inhaler AQI heat wave water", topics=["heat"])
    assert results and set(ids(results)) <= {"heat-tips", "heat-heart"}


def test_several_topics_match_any(retriever):
    results = retriever.search("mosquito smog heat", topics=["vector_borne", "air_quality"])
    assert set(ids(results)) <= {"mosquito-bites", "smog-asthma", "smog-general"}


def test_condition_filter_keeps_general_cards(retriever):
    results = retriever.search("smog AQI asthma inhaler heart heat", conditions=["asthma"], k=8)
    got = set(ids(results))
    assert "smog-asthma" in got and "smog-general" in got  # asthma card + "none" cards
    assert "heat-heart" not in got  # tagged heart_disease/elderly only


def test_condition_without_specific_cards_gets_only_general(retriever):
    results = retriever.search("heart heat exertion", conditions=["pregnancy"], k=8)
    assert "heat-heart" not in ids(results)


def test_threshold_drops_weak_matches(tmp_path):
    strict = test_retriever(tmp_path / "index", min_score=0.99)
    assert strict.search("smog asthma inhaler") == []


def test_unrelated_query_returns_empty_list(retriever):
    assert retriever.search("quantum chromodynamics lattice gauge") == []
    assert retriever.search("   ") == []


def test_one_result_per_card_even_with_many_chunks(tmp_path):
    cards = [*CORPUS, make_card("long-heat", LONG_BODY + "\n\nheat wave water shade " * 3, topics="heat")]
    r = test_retriever(tmp_path / "index", cards=cards)
    assert r.index.count() > len(cards)  # the long card has several chunks
    results = r.search("heat wave water shade " + " ".join(f"word{i}x1" for i in range(8)), k=8)
    assert len(ids(results)) == len(set(ids(results)))
    assert "long-heat" in ids(results)


def test_k_is_respected_and_bounded(retriever):
    assert len(retriever.search("smog AQI heat water mosquito", k=2)) <= 2
    assert len(retriever.search("smog AQI heat water mosquito", k=100)) <= 8


def test_results_are_sorted_by_score(retriever):
    scores = [r.score for r in retriever.search("smog AQI heat water", k=5)]
    assert scores == sorted(scores, reverse=True)


def test_build_where_shapes():
    assert build_where(None, None) is None
    assert build_where(["heat"], None) == {"topic_heat": True}
    assert build_where(["uv", "heat"], None) == {"$or": [{"topic_heat": True}, {"topic_uv": True}]}
    assert build_where(None, ["asthma"]) == {"$or": [{"cond_asthma": True}, {"cond_none": True}]}
    assert build_where(None, ["none"]) == {"cond_none": True}
    assert build_where(["heat"], ["asthma"]) == {
        "$and": [{"topic_heat": True}, {"$or": [{"cond_asthma": True}, {"cond_none": True}]}]
    }


@pytest.mark.parametrize(("topics", "conditions"), [(["weather"], None), (None, ["flu"])])
def test_unknown_filter_values_are_rejected(topics, conditions):
    with pytest.raises(ValueError):
        build_where(topics, conditions)


def test_missing_index_raises_a_clear_error(tmp_path):
    index = KnowledgeIndex(tmp_path / "nothing-here")
    with pytest.raises(KnowledgeIndexMissing, match="build_knowledge_index"):
        index.count()
    assert not (tmp_path / "nothing-here").exists()  # reading never creates an empty index


def test_rebuild_replaces_the_old_collection(tmp_path):
    index = KnowledgeIndex(tmp_path / "index")
    index.build(CORPUS, HashingEmbedder())
    index.build(CORPUS[:2], HashingEmbedder())
    assert index.count() == 2
    assert index.stored_version == knowledge_version(CORPUS[:2], HashingEmbedder().name)


def test_shared_search_uses_the_shared_retriever(retriever):
    set_retriever(retriever)
    assert ids(search_health_knowledge("smog asthma inhaler", k=1)) == ["smog-asthma"]


def test_shared_retriever_without_index_raises(tmp_path, monkeypatch):
    settings = make_settings(knowledge_index_dir=tmp_path / "missing", knowledge_cards_dir=tmp_path / "cards")
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
    with pytest.raises(KnowledgeIndexMissing):
        search_health_knowledge("heat")


def test_outdated_index_without_auto_rebuild_is_used_and_model_not_loaded(tmp_path, monkeypatch):
    test_retriever(tmp_path / "index")  # built with the fake embedder's name
    cards_dir = write_cards(tmp_path / "cards", {"heat-tips": card_text("heat-tips", "Water and shade. " * 30)})
    settings = make_settings(
        knowledge_index_dir=tmp_path / "index", knowledge_cards_dir=cards_dir, knowledge_auto_rebuild=False,
        knowledge_model_cache_dir=tmp_path / "models",
    )
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
    r = retrieval.get_retriever()
    assert isinstance(r, KnowledgeRetriever) and r.min_score == settings.knowledge_min_score
    assert r.embedder._model is None  # lazy: nothing loaded or downloaded yet
    assert retrieval.get_retriever() is r  # created once
