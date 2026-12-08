"""Knowledge cards: front matter, ids, sources, word limits and the safety filter."""

import pytest

from app.ai.fallback_config import SOURCES
from app.ai.knowledge import config as cfg
from app.ai.knowledge.cards import load_cards, parse_card, validate_cards
from app.ai.knowledge.errors import KnowledgeCardError
from app.core.config import BACKEND_DIR
from app.services.travel import plan_config
from tests.unit.ai.knowledge.helpers import card_text, make_card, write_cards

pytestmark = pytest.mark.unit

CARDS_DIR = BACKEND_DIR / "knowledge" / "cards"
BODY = "Drink water often during a heat wave and rest in the shade. " * 10  # 120 words


@pytest.fixture(scope="module")
def real_cards():
    return load_cards(CARDS_DIR)


def test_real_cards_load_and_count(real_cards):
    assert 40 <= len(real_cards) <= 70
    assert len({c.id for c in real_cards}) == len(real_cards)


def test_real_cards_pass_all_cross_checks(real_cards):
    # sources, URL consistency, word limit and the deterministic safety filter
    assert validate_cards(real_cards) == []


def test_every_card_is_marked_for_medical_review(real_cards):
    assert {c.review_status for c in real_cards} == {"needs_medical_review"}


def test_every_topic_is_covered(real_cards):
    covered = {t for c in real_cards for t in c.topics}
    assert covered == set(cfg.TOPICS)


def test_every_source_id_resolves_to_a_card(real_cards):
    used = {c.source_id for c in real_cards}
    assert set(SOURCES) <= used
    for ids in plan_config.SOURCE_IDS.values():
        assert set(ids) <= set(SOURCES)


def test_verified_urls_match_the_approved_sources(real_cards):
    for card in real_cards:
        assert card.url == SOURCES[card.source_id].url
        assert card.url_verified is (card.url is not None)


def test_plan_source_ids_cover_every_plan_source_text():
    texts = {v for k, v in vars(plan_config).items() if k.startswith("SOURCE_") and isinstance(v, str)}
    assert texts == set(plan_config.SOURCE_IDS)


def test_parse_valid_card():
    card = make_card("heat-tips", BODY, topics="heat, hydration", conditions="none, elderly")
    assert card.topics == ("heat", "hydration") and card.conditions == ("none", "elderly")
    assert card.words == 120


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("no front matter here", "front matter"),
        (card_text("Bad_Id", BODY), "id"),
        (card_text("ok-id", BODY, topics="weather"), "topics"),
        (card_text("ok-id", BODY, conditions="flu"), "conditions"),
        (card_text("ok-id", BODY, topics="heat, heat"), "twice"),
        (card_text("ok-id", BODY, url="https://example.org/x", url_verified=False), "url"),
        (card_text("ok-id", BODY, url=None, url_verified=True), "url_verified"),
        (card_text("ok-id", BODY, extra="colour: blue\n"), "colour"),
        ("---\n: [\n---\nbody\n", "YAML"),
    ],
)
def test_invalid_front_matter_is_rejected(text, message):
    with pytest.raises(KnowledgeCardError) as error:
        parse_card(text, "x.md")
    assert message.lower() in str(error.value).lower()


def test_id_must_match_file_name(tmp_path):
    write_cards(tmp_path, {"other-name": card_text("heat-tips", BODY)})
    with pytest.raises(KnowledgeCardError, match="file name"):
        load_cards(tmp_path)


def test_empty_or_missing_folder(tmp_path):
    with pytest.raises(KnowledgeCardError):
        load_cards(tmp_path / "missing")
    with pytest.raises(KnowledgeCardError):
        load_cards(tmp_path)


def test_validate_flags_unknown_source_word_limit_and_safety():
    cards = [
        make_card("unknown-source", BODY, source_id="not_a_source"),
        make_card("too-short", "Drink water in the heat."),
        make_card("unsafe-dose", BODY + " Take 500 mg of paracetamol.", source_id="who_heat"),
        make_card("bad-url", BODY, source_id="cpcb_aqi", url="https://example.org/aqi", url_verified=True),
    ]
    problems = "\n".join(validate_cards(cards))
    assert "unknown source_id 'not_a_source'" in problems
    assert "too-short: 5 words" in problems
    assert "unsafe-dose: safety rule 'dose'" in problems
    assert "unsafe-dose: safety rule 'medicine_name'" in problems
    assert "bad-url: url differs" in problems
    assert "has no knowledge card" in problems  # this small set misses most sources


def test_validate_flags_duplicate_ids():
    card = make_card("same-id", BODY)
    assert any("duplicate" in p for p in validate_cards([card, card]))
