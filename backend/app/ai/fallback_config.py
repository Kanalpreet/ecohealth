"""Approved sources and template advice texts (app/ai/fallback.py).

The template advice is what users see when AI is off, over its limit or failing. Each
text names the source it paraphrases. Texts marked OWN JUDGEMENT are not taken from a
source and MUST be reviewed by a doctor before the user study. Wording rules: no
medicine names except "inhaler", no doses, no diagnosis; every text passes the safety
filter (a unit test checks all of them).

Change TEMPLATE_VERSION whenever any text, rule or source here changes.
"""

from typing import Final

from app.ai.schemas import SourceRef

TEMPLATE_VERSION: Final = "1.0.0"

# How long advice stays valid (environment cache TTL is 30 min; forecasts change slowly).
ADVICE_VALID_HOURS: Final = 3

DISCLAIMER: Final = (
    "EcoHealth is a risk-awareness tool, not medical advice and not a diagnosis. Levels and scores "
    "are estimates from environmental data and simplified thresholds that are pending review by a "
    "doctor; the advice is general guidance. In an emergency or if you feel unwell, contact a "
    "qualified healthcare professional."
)

# Approved sources (the same ids will be offered to the LLM and the RAG index in A2/A3).
# url=None until the team records a verified link for each.
SOURCES: Final[dict[str, SourceRef]] = {
    "cpcb_aqi": SourceRef(title="National Air Quality Index (2014)", publisher="Central Pollution Control Board (CPCB), MoEFCC"),
    "mohfw_air": SourceRef(title="Air pollution health advisories", publisher="Ministry of Health and Family Welfare (MoHFW)"),
    "ndma_heat": SourceRef(
        title="Guidelines for Preparation of Action Plan - Prevention and Management of Heat Wave (2019)",
        publisher="National Disaster Management Authority (NDMA)",
    ),
    "who_heat": SourceRef(title="Heat and health", publisher="World Health Organization (WHO)"),
    "ndma_cold": SourceRef(title="Cold Wave Guidelines (2021)", publisher="National Disaster Management Authority (NDMA)"),
    "who_uv": SourceRef(title="Global Solar UV Index: A Practical Guide (2002)", publisher="World Health Organization (WHO)"),
    "gina_2024": SourceRef(title="Global Strategy for Asthma Management and Prevention (2024)", publisher="Global Initiative for Asthma (GINA)"),
    "gold_2024": SourceRef(title="Global Strategy for Prevention, Diagnosis and Management of COPD (2024)", publisher="Global Initiative for Chronic Obstructive Lung Disease (GOLD)"),
    "wms_altitude": SourceRef(title="Clinical Practice Guidelines for Prevention and Treatment of Acute Altitude Illness (2019 update)", publisher="Wilderness Medical Society"),
    "cdc_altitude": SourceRef(title="CDC Yellow Book 2024: High-Elevation Travel & Altitude Illness", publisher="US Centers for Disease Control and Prevention (CDC)"),
}

# Advice tiers by the engine's level. Low gets only the general texts.
Tier = str  # "moderate" | "high" | "very_high"
LEVEL_TIERS: Final[dict[str, tuple[Tier, ...]]] = {
    "Low": (),
    "Moderate": ("moderate",),
    "High": ("high",),
    "Very High": ("very_high", "high"),
    "Dangerous": ("very_high", "high"),
}

# factor -> tier -> [(text, source id or None)]. The member's top factors (max 2) are used.
FACTOR_ACTIONS: Final[dict[str, dict[Tier, tuple[tuple[str, str | None], ...]]]] = {
    "air_quality": {
        "moderate": (("If breathing feels uncomfortable, take it easier outdoors.", "cpcb_aqi"),),
        "high": (
            ("Move exercise and long outdoor activities indoors today.", "cpcb_aqi"),
            ("Keep windows closed while outdoor air is most polluted.", "mohfw_air"),
        ),
        "very_high": (("Stay indoors as much as possible and avoid outdoor exertion.", "cpcb_aqi"),),
    },
    "heat": {
        "moderate": (("Drink water regularly, even if you do not feel thirsty.", "ndma_heat"),),
        "high": (
            ("Avoid going out in the sun between 12:00 and 15:00.", "ndma_heat"),
            ("Wear light, loose, light-coloured cotton clothes and cover your head outdoors.", "ndma_heat"),
            ("Drink water regularly, even if you do not feel thirsty.", "ndma_heat"),
        ),
        "very_high": (("Stay in the coolest place available and avoid strenuous activity.", "who_heat"),),
    },
    "cold": {
        "moderate": (("Wear layers and keep your head, hands and feet covered outdoors.", "ndma_cold"),),
        "high": (
            ("Limit time outdoors in the early morning and late at night, when it is coldest.", "ndma_cold"),
            ("Wear layers and keep your head, hands and feet covered outdoors.", "ndma_cold"),
        ),
        "very_high": (("Stay in a warm room as much as possible.", "ndma_cold"),),
    },
    "temperature_swing": {  # OWN JUDGEMENT wording
        "moderate": (("Carry an extra layer for the change between day and night temperatures.", None),),
        "high": (("Carry an extra layer for the change between day and night temperatures.", None),),
        "very_high": (),
    },
    "uv": {
        "moderate": (("Use a hat, sunglasses and sunscreen when outdoors around midday.", "who_uv"),),
        "high": (
            ("Seek shade from late morning to mid-afternoon, when UV is strongest.", "who_uv"),
            ("Use a hat, sunglasses and sunscreen when outdoors around midday.", "who_uv"),
        ),
        "very_high": (("Avoid being outside in the midday sun.", "who_uv"),),
    },
    "altitude": {  # travel context only
        "moderate": (("Go up slowly and rest on arrival before going higher.", "wms_altitude"),),
        "high": (
            ("Go up slowly and rest on arrival before going higher.", "wms_altitude"),
            ("If anyone feels unwell at altitude, do not go higher and get medical advice promptly.", "wms_altitude"),
        ),
        "very_high": (),
    },
}

# Extra texts for approved condition codes when one of `factors` is a top factor and the
# level is at least `min_level`. (condition, factors, min_level, text, source)
CONDITION_ACTIONS: Final[tuple[tuple[str, tuple[str, ...], str, str, str | None], ...]] = (
    ("asthma", ("air_quality", "cold", "temperature_swing"), "Moderate", "Keep your inhaler with you and use it as prescribed.", "gina_2024"),
    ("copd", ("air_quality", "cold", "temperature_swing"), "Moderate", "Keep your inhaler with you and use it as prescribed.", "gold_2024"),
    ("heart_disease", ("heat", "cold"), "High", "Avoid strenuous activity during the hottest or coldest part of the day.", "who_heat"),
)
# Young children and older adults are named as vulnerable in the NDMA heat-wave guidelines.
VULNERABLE_AGE_HEAT_TEXT: Final = ("Check on them often during the hottest hours.", "ndma_heat")

# General texts, used to reach the minimum of two actions.
LOW_ACTIONS: Final = (
    "Conditions look fine for usual activities today.",
    "Check again later, as conditions can change during the day.",
)
GENERAL_ACTIONS: Final = (
    "Check again later, as conditions can change during the day.",
    "If anyone feels unwell, contact a qualified healthcare professional.",
)

FACTOR_LABELS: Final[dict[str, str]] = {
    "air_quality": "air quality",
    "heat": "heat",
    "cold": "cold",
    "temperature_swing": "day-night temperature change",
    "uv": "UV",
    "altitude": "altitude",
}

# Why a condition matters, per approved code (risk_config.CONDITION_MULTIPLIERS pathways).
CONDITION_REASONS: Final[dict[str, str]] = {
    "asthma": "asthma increases sensitivity to air quality and cold",
    "copd": "COPD increases sensitivity to air quality, cold and altitude",
    "heart_disease": "heart disease increases sensitivity to heat, cold and air quality",
    "diabetes": "diabetes increases sensitivity to heat",
    "pregnancy": "pregnancy increases sensitivity to heat and air quality",
}

TEMPLATE_NOTE: Final = "Showing standard advice based on the risk engine (AI-written advice is not available right now)."
