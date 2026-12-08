"""Chunking and the knowledge version hash."""

import pytest

from app.ai.knowledge import config as cfg
from app.ai.knowledge.chunking import chunk_card, chunk_cards, estimate_tokens
from app.ai.knowledge.index import knowledge_version
from tests.unit.ai.knowledge.helpers import CORPUS, LONG_BODY, make_card

pytestmark = pytest.mark.unit


def test_short_card_is_one_chunk_with_title_and_labels():
    card = make_card("heat-heart", "Avoid exertion in the hottest hours. " * 20, title="Heart disease in heat",
                     conditions="heart_disease, elderly")
    [chunk] = chunk_card(card)
    assert chunk.chunk_id == "heat-heart#0" and chunk.index == 0
    assert chunk.text == card.body
    assert chunk.embed_text.startswith("Heart disease in heat\n")
    assert "heart disease" in chunk.embed_text and "older adults" in chunk.embed_text


def test_long_card_is_split_within_limits_with_overlap():
    card = make_card("long-card", LONG_BODY)
    chunks = chunk_card(card)
    assert len(chunks) >= 2
    assert [c.index for c in chunks] == list(range(len(chunks)))
    for c in chunks:
        assert estimate_tokens(c.text) <= cfg.CHUNK_MAX_TOKENS
    for c in chunks[1:]:
        assert c.text.startswith("... ")  # overlap with the previous chunk
    # every paragraph appears in some chunk
    for i in range(8):
        assert any(f"Paragraph {i} " in c.text for c in chunks)


def test_heading_starts_a_new_chunk():
    body = "Intro paragraph about heat and water. " * 5 + "\n\n## Second section\n\nShade and rest advice. " * 1
    chunks = chunk_card(make_card("with-heading", body * 1))
    assert len(chunks) == 2
    assert chunks[1].text.startswith("## Second section")


def test_one_very_long_paragraph_is_split():
    card = make_card("one-para", " ".join(f"w{i}." for i in range(600)))
    chunks = chunk_card(card)
    assert len(chunks) >= 2
    assert all(estimate_tokens(c.text) <= cfg.CHUNK_MAX_TOKENS for c in chunks)


def test_bad_chunk_settings_are_rejected():
    with pytest.raises(ValueError):
        chunk_card(CORPUS[0], max_tokens=100, target_tokens=200)


def test_chunking_is_deterministic():
    assert chunk_cards(CORPUS) == chunk_cards(CORPUS)


def test_knowledge_version_is_stable_and_sensitive():
    v1 = knowledge_version(CORPUS, "model-a")
    assert v1 == knowledge_version(list(reversed(CORPUS)), "model-a")  # order does not matter
    assert len(v1) == 16
    assert v1 != knowledge_version(CORPUS, "model-b")
    changed = [*CORPUS[:-1], make_card("mosquito-bites", "A different body about nets and water. " * 3)]
    assert v1 != knowledge_version(changed, "model-a")
    assert v1 != knowledge_version(CORPUS[:-1], "model-a")


def test_knowledge_version_changes_with_chunk_settings(monkeypatch):
    v1 = knowledge_version(CORPUS, "model-a")
    monkeypatch.setattr(cfg, "CHUNK_MAX_TOKENS", cfg.CHUNK_MAX_TOKENS + 1)
    assert knowledge_version(CORPUS, "model-a") != v1
