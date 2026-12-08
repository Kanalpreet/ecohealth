"""Template advice: same shape as AI advice, engine levels unchanged, every text safe."""

from datetime import timedelta

import pytest

from app.ai import fallback_config as cfg
from app.ai.context import build_pseudonyms
from app.ai.fallback import family_template_advice, member_actions, trip_template_advice
from app.ai.safety import check_text
from app.ai.schemas import MAX_ACTIONS, MIN_ACTIONS, FamilyAdvice, TripAdvice
from app.services.risk.risk_config import LEVEL_ORDER
from app.services.travel.plan import build_plan
from tests.unit.ai.helpers import (
    NOW,
    assessments_for,
    clean_snapshot,
    family,
    heat_snapshot,
    member,
    smog_snapshot,
)
from tests.unit.risk.helpers import make_snapshot
from tests.unit.travel.helpers import NOW as TRIP_NOW
from tests.unit.travel.helpers import leh_trip

pytestmark = pytest.mark.unit

SOURCES = list(cfg.SOURCES.values())


def advice_for(snapshot, members=None):
    members = members or family()
    assessments = assessments_for(members, snapshot)
    return members, assessments, family_template_advice(members, assessments, generated_at=NOW)


def assert_card_is_safe(card):
    for text in [*card.actions, card.why]:
        assert check_text(text, expected_level=card.level) == [], text


@pytest.mark.parametrize("snapshot_factory", [smog_snapshot, heat_snapshot, clean_snapshot])
def test_family_template_has_the_advice_shape_and_engine_values(snapshot_factory):
    members, assessments, advice = advice_for(snapshot_factory())
    assert isinstance(advice, FamilyAdvice)
    assert advice.status == "ready" and advice.source == "template" and advice.prompt_version is None
    assert advice.valid_until == NOW + timedelta(hours=cfg.ADVICE_VALID_HOURS)
    assert "risk-awareness tool, not medical advice" in advice.disclaimer
    assert advice.template_version == cfg.TEMPLATE_VERSION and advice.engine_version
    assert advice.notes == [cfg.TEMPLATE_NOTE]
    for m, card in zip(members, advice.members, strict=True):
        a = assessments[m.id]
        assert (card.member_id, card.level, card.score, card.top_factors) == (m.id, a.level, a.score, a.top_factors)
        assert MIN_ACTIONS <= len(card.actions) <= MAX_ACTIONS
        assert all(s in SOURCES for s in card.sources)
        assert_card_is_safe(card)
    assert check_text(advice.summary) == []


def test_relation_labels_match_the_pseudonym_map():
    members = family()
    pmap = build_pseudonyms(members)
    advice = family_template_advice(members, assessments_for(members, smog_snapshot()), generated_at=NOW, pseudonyms=pmap)
    assert [c.relation for c in advice.members] == ["Member 1", "Member 2", "Member 3"]


def test_asthma_in_smog_gets_the_inhaler_line_and_air_sources():
    _, _, advice = advice_for(smog_snapshot())
    priya = advice.members[0]
    assert "air_quality" in priya.top_factors
    assert "Keep your inhaler with you and use it as prescribed." in priya.actions
    assert cfg.SOURCES["cpcb_aqi"] in priya.sources and cfg.SOURCES["gina_2024"] in priya.sources
    assert "asthma increases sensitivity" in priya.why.lower()


def test_heat_for_a_young_child_adds_the_check_on_them_line():
    _, _, advice = advice_for(heat_snapshot())
    aarav = advice.members[2]
    assert "heat" in aarav.top_factors
    assert cfg.VULNERABLE_AGE_HEAT_TEXT[0] in aarav.actions
    assert "age group (child)" in aarav.why.lower()


def test_high_levels_always_keep_the_feel_unwell_line():
    _, _, advice = advice_for(heat_snapshot())
    for card in advice.members:
        if LEVEL_ORDER.index(card.level) >= LEVEL_ORDER.index("High"):
            assert cfg.GENERAL_ACTIONS[1] in card.actions


def test_low_level_gets_the_low_texts():
    actions, sources = member_actions("Low", [], [], 30)
    assert actions == list(cfg.LOW_ACTIONS) and sources == []


def test_missing_data_is_reported_and_member_without_data_still_gets_a_card():
    members = family()[:1]
    snapshot = make_snapshot(air=False, temperature=30.0)
    assessments = assessments_for(members, snapshot)
    advice = family_template_advice(members, assessments, generated_at=NOW)
    assert "No data for: air quality" in advice.members[0].why

    empty = family_template_advice(family(), {}, generated_at=NOW)
    for card in empty.members:
        assert card.level is None and card.score is None and len(card.actions) >= MIN_ACTIONS
    assert "unavailable" in empty.summary


def test_template_advice_is_deterministic():
    members = family()
    assessments = assessments_for(members, smog_snapshot())
    a = family_template_advice(members, assessments, generated_at=NOW)
    b = family_template_advice(members, assessments, generated_at=NOW)
    assert a.model_dump(exclude={"members"}) == b.model_dump(exclude={"members"})
    assert [c.model_dump(exclude={"member_id"}) for c in a.members] == [c.model_dump(exclude={"member_id"}) for c in b.members]


def test_every_configured_text_passes_the_safety_filter():
    texts = [*cfg.LOW_ACTIONS, *cfg.GENERAL_ACTIONS, cfg.VULNERABLE_AGE_HEAT_TEXT[0], cfg.TEMPLATE_NOTE]
    # (The fixed DISCLAIMER is not checked: it says "not a diagnosis" on purpose.)
    texts += [t for tiers in cfg.FACTOR_ACTIONS.values() for items in tiers.values() for t, _ in items]
    texts += [text for _, _, _, text, _ in cfg.CONDITION_ACTIONS]
    texts += list(cfg.CONDITION_REASONS.values())
    for text in texts:
        assert check_text(text) == [], text
    used = {s for tiers in cfg.FACTOR_ACTIONS.values() for items in tiers.values() for _, s in items if s}
    used |= {s for *_, s in cfg.CONDITION_ACTIONS if s} | {cfg.VULNERABLE_AGE_HEAT_TEXT[1]}
    assert used <= set(cfg.SOURCES)


def test_trip_template_builds_on_the_trip_plan():
    trip = leh_trip()
    plan = build_plan(trip, {}, TRIP_NOW)
    members = [member("Papa", 68, ["heart_disease"]), member("Priya", 34, ["asthma"])]
    members[0].id, members[1].id = trip.travellers[0].member_id, trip.travellers[1].member_id
    advice = trip_template_advice(plan, members, generated_at=TRIP_NOW)
    assert isinstance(advice, TripAdvice)
    assert advice.trip_id == trip.trip_id and advice.plan_version == plan.plan_version
    assert advice.engine_version == plan.engine_version and advice.source == "template"
    for traveller, card in zip(plan.travellers, advice.members, strict=True):
        assert (card.member_id, card.level, card.score) == (traveller.member_id, traveller.level, traveller.score)
        assert MIN_ACTIONS <= len(card.actions) <= MAX_ACTIONS
        assert_card_is_safe(card)
    if plan.altitude.risk_category in ("moderate", "high"):
        assert any("go up slowly" in a.lower() for a in advice.members[0].actions)
        assert "Altitude risk" in advice.summary
    assert check_text(advice.summary) == []
