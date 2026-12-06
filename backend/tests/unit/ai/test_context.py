"""Privacy: nothing identifying reaches an LLM prompt; labels map back to member ids."""

import json
import re
import uuid

import pytest

from app.ai.context import assert_no_personal_data, build_family_context, build_pseudonyms, build_trip_context
from app.ai.errors import PrivacyViolation
from app.ai.prompts import BASE_SYSTEM_RULES
from app.services.travel.plan import build_plan
from tests.unit.ai.helpers import (
    HOME_LAT,
    HOME_LON,
    NOW,
    USER_EMAIL,
    USER_ID,
    assessments_for,
    family,
    member,
    smog_snapshot,
)
from tests.unit.travel.helpers import NOW as TRIP_NOW
from tests.unit.travel.helpers import leh_trip

pytestmark = pytest.mark.unit

FORBIDDEN_WORDS = ("Priya", "Rajesh", "Sharma", "Aarav", "priya@example.com", USER_EMAIL, "98765")


def build(members=None, **kwargs):
    members = members or family()
    snapshot = smog_snapshot()
    context, pmap = build_family_context(
        members, assessments_for(members, snapshot), generated_at=NOW, area_name="New Delhi",
        account_name="Priya Sharma", secrets=[USER_ID, USER_EMAIL, HOME_LAT, HOME_LON], **kwargs,
    )
    return members, snapshot, context, pmap


def test_members_become_labels_that_map_back_to_ids():
    members, _, context, pmap = build()
    assert [m.label for m in context.members] == ["Member 1", "Member 2", "Member 3"]
    for m, ctx in zip(members, context.members, strict=True):
        assert pmap.member_id(ctx.label) == m.id and pmap.label(m.id) == ctx.label


def test_relation_is_used_as_label_when_known_and_kept_unique():
    members = [member("A One", 40, relation="father"), member("B Two", 70, relation="Father"), member("C Three", 9)]
    pmap = build_pseudonyms(members)
    assert list(pmap.label_to_id) == ["Father", "Father 2", "Member 3"]


def test_prompt_contains_no_name_email_phone_id_or_coordinate():
    members, snapshot, context, _ = build()
    prompt = BASE_SYSTEM_RULES + "\n" + context.to_prompt_json()
    for word in FORBIDDEN_WORDS:
        assert word.lower() not in prompt.lower(), word
    for m in members:
        assert str(m.id) not in prompt and m.id.hex not in prompt
    assert str(USER_ID) not in prompt
    assert not re.search(r"\b[0-9a-f]{8}-[0-9a-f]{4}-", prompt)
    assert not re.search(r"\d+\.\d{3,}", prompt)  # nothing coordinate-like
    for coordinate in (HOME_LAT, HOME_LON, str(snapshot.latitude), str(snapshot.longitude)):
        assert coordinate not in prompt


def test_names_inside_free_text_are_replaced_by_labels():
    _, _, context, _ = build()
    priya, rajesh = context.members[0], context.members[1]
    assert priya.routines[0].activity == "Morning run with Member 2"
    walk = rajesh.routines[0].activity
    assert "[email removed]" in walk and "[number removed]" in walk


def test_sent_fields_are_the_approved_ones():
    members, _, context, _ = build()
    data = json.loads(context.to_prompt_json())
    assert data["area"] == "New Delhi" and data["context"] == "home"
    first = data["members"][0]
    assert set(first) <= {
        "label", "age", "age_group", "conditions", "sensitivity", "level", "score", "top_factors",
        "contributions_pct", "missing_factors", "routines",
    }
    assert first["age"] == 34 and first["conditions"] == ["asthma"]
    # Unapproved condition codes (free-form) are dropped.
    assert data["members"][1]["conditions"] == ["heart_disease"]
    assert "aqi" in data["environment"] and "temperature_c" in data["environment"]


def test_levels_and_scores_are_exactly_the_engine_values():
    members = family()
    assessments = assessments_for(members, smog_snapshot())
    context, _ = build_family_context(members, assessments, generated_at=NOW)
    for m, ctx in zip(members, context.members, strict=True):
        assert (ctx.level, ctx.score, ctx.top_factors) == (assessments[m.id].level, assessments[m.id].score, assessments[m.id].top_factors)


def test_unknown_environment_inputs_are_never_forwarded():
    members = family()[:1]
    assessments = assessments_for(members, smog_snapshot())
    a = assessments[members[0].id]
    assessments[members[0].id] = a.model_copy(update={"inputs": {**a.inputs, "home_lat": 28.6139, "street": "12 MG Road"}})
    context, _ = build_family_context(members, assessments, generated_at=NOW)
    assert "home_lat" not in context.environment and "street" not in context.environment


def test_privacy_check_raises_without_revealing_the_value():
    members = family()
    pmap = build_pseudonyms(members, other_secrets=[USER_ID, HOME_LAT])
    cases = {
        "Advice for Priya": "name",
        f"user {USER_ID}": "id",
        "mail it-x@example.com": "email",
        "call +91 98765 43210": "phone",
        "home at 28.6139, 77.2090": "coordinate",
        "home lat 28.61": "coordinate",
    }
    for text, kind in cases.items():
        with pytest.raises(PrivacyViolation) as info:
            assert_no_personal_data(text, pmap)
        assert kind in str(info.value)
        assert "Priya" not in str(info.value) and "28.61" not in str(info.value)
    assert_no_personal_data("Member 1: AQI 245 (Poor), 41.5 °C", pmap)  # fine


def test_trip_context_has_places_and_levels_but_no_names_coordinates_or_hospitals():
    trip = leh_trip()
    plan = build_plan(trip, {}, TRIP_NOW)
    members = [
        member("Papa Kumar", 68, ["heart_disease"]),
        member("Priya Kumar", 34, ["asthma"]),
    ]
    members[0].id, members[1].id = trip.travellers[0].member_id, trip.travellers[1].member_id
    # The plan's own warnings use the travellers' names; they must be replaced.
    members[0].name, members[1].name = trip.travellers[0].profile.name, trip.travellers[1].profile.name
    context, pmap = build_trip_context(plan, members, trip_type=trip.trip_type, secrets=[USER_ID])
    prompt = context.to_prompt_json()
    assert "Papa" not in prompt and "Priya" not in prompt
    assert trip.name not in prompt  # the trip name is free text: never sent
    assert "Leh" in prompt and context.trip.stops[1].place == trip.stops[1].place
    for s in trip.stops:
        assert f"{s.lat}" not in prompt and f"{s.lon}" not in prompt
    assert "Hospital" not in prompt
    assert [t.level for t in context.trip.travellers] == [t.level for t in plan.travellers]
    assert pmap.member_id(context.trip.travellers[0].label) == trip.travellers[0].member_id


def test_member_without_assessment_is_sent_without_level():
    members = family()
    context, _ = build_family_context(members, {}, generated_at=NOW)
    assert all(m.level is None and m.score is None for m in context.members)
    assert isinstance(uuid.uuid4(), uuid.UUID)
