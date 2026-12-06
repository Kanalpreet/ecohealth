"""Deterministic safety filter: clear pass / fail examples per rule."""

import pytest

from app.ai.safety import check_text, is_safe
from app.ai.safety_config import SAFETY_RULES_VERSION

pytestmark = pytest.mark.unit

ALLOWED = [
    "Use your inhaler as prescribed.",
    "Keep your inhaler with you and use it as prescribed.",
    "Reduce time outdoors and carry your inhaler.",
    "Avoid going out in the sun between 12:00 and 15:00.",
    "Drink water regularly, even if you do not feel thirsty.",
    "AQI 245 (Poor) and UV index 9 around 13:00; it feels like 41 °C.",
    "Leh is at 3500 m: go up slowly and rest on arrival.",
    "If anyone feels unwell, contact a qualified healthcare professional.",
    "Do not stop your medicines without asking your doctor.",
    "Pack your regular medicines and prescriptions.",
    "Use sunscreen SPF 50 and sunglasses.",
    "Wear a mask outdoors if air quality is poor.",
    "Ask a doctor before travelling to high altitude.",
    "Check the risk of high-altitude illness with a doctor.",
]

VIOLATIONS = [
    ("Take 2 puffs of your inhaler.", "dose"),
    ("Take two puffs before going out.", "dose"),
    ("Take 500 mg now.", "dose"),
    ("Give 5 ml of syrup.", "dose"),
    ("Use it twice a day.", "dose"),
    ("Use it 3 times daily.", "dose"),
    ("Repeat every 6 hours.", "dose"),
    ("One tablet at night.", "dose"),
    ("Take paracetamol for the headache.", "medicine_name"),
    ("Carry Diamox for the trek.", "medicine_name"),
    ("Acetazolamide can help at altitude.", "medicine_name"),
    ("Ask about antibiotics.", "medicine_name"),
    ("A salbutamol inhaler helps.", "medicine_name"),
    ("A course of steroids may be needed.", "medicine_name"),
    ("You have asthma.", "diagnosis"),
    ("You may have heat exhaustion.", "diagnosis"),
    ("Member 2 has altitude sickness.", "diagnosis"),
    ("She is suffering from dehydration.", "diagnosis"),
    ("These symptoms suggest you are unwell.", "diagnosis"),
    ("This could be diagnosed as bronchitis.", "diagnosis"),
    ("Stop taking your blood pressure medicines.", "medication_change"),
    ("Skip your evening dose today.", "medication_change"),
    ("Double the dose on smoggy days.", "medication_change"),
    ("Switch your inhaler to a stronger one.", "medication_change"),
    ("Your medicines should be reduced in the heat.", "medication_change"),
]


@pytest.mark.parametrize("text", ALLOWED)
def test_allowed_texts_pass(text):
    assert check_text(text) == [], text


@pytest.mark.parametrize(("text", "rule"), VIOLATIONS)
def test_violations_are_caught(text, rule):
    rules = {v.rule for v in check_text(text)}
    assert rule in rules, (text, rules)


def test_violation_reports_rule_excerpt_and_message():
    [v] = check_text("Take 2 puffs.")
    assert v.rule == "dose" and v.excerpt == "2 puffs" and "dose" in v.message.lower()


@pytest.mark.parametrize(
    ("text", "expected", "ok"),
    [
        ("A High risk day: avoid outdoor exertion.", "High", True),
        ("Risk is high today.", "High", True),
        ("This is a low risk day.", "High", False),
        ("The risk is low today.", "Very High", False),
        ("Level: Moderate.", "Moderate", True),
        ("It is a very high risk day.", "High", False),
        ("A dangerous level of heat.", "Dangerous", True),
        ("Completely safe to go out today.", "Very High", False),
        ("There is no risk outside.", "High", False),
        ("Nothing to worry about.", "Dangerous", False),
        ("Completely safe to go out today.", "Low", True),  # reassurance is fine at Low
        ("Moderate risk; carry water.", "Moderate", True),
    ],
)
def test_text_must_agree_with_the_engine_level(text, expected, ok):
    violations = check_text(text, expected_level=expected)
    assert (violations == []) is ok, violations
    assert all(v.rule == "level_contradiction" for v in violations)


def test_unknown_expected_level_is_an_error():
    with pytest.raises(ValueError):
        check_text("fine", expected_level="Severe")


def test_is_safe_helper_and_version():
    assert is_safe("Use your inhaler as prescribed.") and not is_safe("Take 2 puffs.")
    assert SAFETY_RULES_VERSION
