"""Deterministic safety filter: clear pass / fail examples per rule."""

import pytest

from app.ai.safety import check_percentages, check_text, is_safe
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


# Safety rules 1.1.0 (go A2): each fix, allowed and still blocked.
ALLOWED_1_1 = [
    # volumes of water / fluids / ORS
    "Drink 500 ml of water before going out in the heat.",
    "Sip 200 ml of ORS slowly if you have been sweating a lot.",
    "Carry 750 ml of clean drinking water on the walk.",
    "Have 250 ml buttermilk or lemon water with lunch.",
    # frequency far from any medicine word
    "Check the AQI twice a day during smog season.",
    "Look at the heat forecast 3 times a day during a heat wave.",
    "Air the room once a day when outdoor air is cleaner.",
    # conditional "diagnosed with"
    "If you have been diagnosed with asthma, keep your inhaler with you.",
    "People diagnosed with heart disease should avoid exertion in the heat.",
    "Children who have been diagnosed with asthma need extra care on smoggy days.",
    "If your father has been diagnosed with heart disease, plan walks for cooler hours.",
    # still allowed
    "Do not stop your regular medicines.",
    "Do not stop your medicines without asking your doctor.",
    # air concentrations
    "The WHO guideline for PM2.5 is 15 µg/m³ as a 24-hour mean.",
    "PM10 above 45 ug/m3 over a day is above the guideline.",
]

VIOLATIONS_1_1 = [
    ("Give 10 ml of syrup with water.", "dose"),
    ("Take 5 mg in a glass of water.", "dose"),
    ("Give 5 ml now.", "dose"),
    ("Use your inhaler twice a day.", "dose"),
    ("Take the tablets 3 times daily.", "dose"),
    ("Give the medicine every 4 hours.", "dose"),
    ("Check the AQI and take your medicines twice a day.", "dose"),
    ("You have heart disease.", "diagnosis"),
    ("You are suffering from heat exhaustion.", "diagnosis"),
    ("Your father may be diagnosed with heart disease.", "diagnosis"),
    ("This could be diagnosed as bronchitis.", "diagnosis"),
    ("Stop your regular medicines in the heat.", "medication_change"),
]


@pytest.mark.parametrize("text", ALLOWED_1_1)
def test_rules_1_1_allowed(text):
    assert check_text(text) == [], (text, check_text(text))


@pytest.mark.parametrize(("text", "rule"), VIOLATIONS_1_1)
def test_rules_1_1_still_blocked(text, rule):
    rules = {v.rule for v in check_text(text)}
    assert rule in rules, (text, rules)


def test_frequency_rule_stays_inside_its_sentence():
    assert check_text("Check the AQI twice a day. Keep your inhaler with you.") == []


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


@pytest.mark.parametrize(
    ("text", "flagged"),
    [
        ("Air quality is very poor (93.2%) and triggers asthma.", True),
        ("Heat makes up 40 percent of today's risk.", True),
        ("Humidity is 60% and the air feels hot.", False),
        ("The AQI is 313 (Very poor) and PM2.5 is 140 µg/m³.", False),
        ("Keep 80% of your plans and rest often.", False),
        ("UV rises about 10 percent per 1,000 m of altitude.", False),  # a rate, as in a card
    ],
)
def test_percent_next_to_environment_words_is_flagged(text, flagged):
    assert any(v.rule == "percent_as_measurement" for v in check_percentages(text)) is flagged


def test_continue_regular_medicines_as_prescribed_is_allowed():
    assert check_text("Continue regular medicines as prescribed and seek medical help promptly if chest pain occurs.") == []
