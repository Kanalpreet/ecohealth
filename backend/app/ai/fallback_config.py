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

# 1.1.0 (A2): more sources, verified URLs, CDC title as published.
# 1.2.0 (Phase 1): dos/donts per member; reasons for the new condition codes.
TEMPLATE_VERSION: Final = "1.2.0"

# How long advice stays valid (environment cache TTL is 30 min; forecasts change slowly).
ADVICE_VALID_HOURS: Final = 3

DISCLAIMER: Final = (
    "EcoHealth is a risk-awareness tool, not medical advice and not a diagnosis. Levels and scores "
    "are estimates from environmental data and simplified thresholds that are pending review by a "
    "doctor; the advice is general guidance. In an emergency or if you feel unwell, contact a "
    "qualified healthcare professional."
)

# Approved sources. The same ids are used by the knowledge cards (backend/knowledge/cards,
# front matter `source_id`) and plan_config.SOURCE_IDS: every id here has at least one
# card (tests/unit/ai/knowledge/test_cards.py). url is set only when the link was opened
# and matched in a browser (go A2, 2026-12-07); None = not verified yet.
SOURCES: Final[dict[str, SourceRef]] = {
    "who_aqg_2021": SourceRef(
        title="WHO global air quality guidelines: particulate matter (PM2.5 and PM10), ozone, nitrogen dioxide, sulfur dioxide and carbon monoxide (2021)",
        publisher="World Health Organization (WHO)",
        url="https://www.who.int/publications/i/item/9789240034228",
    ),
    "who_air": SourceRef(
        title="Ambient (outdoor) air pollution (fact sheet, 2024)",
        publisher="World Health Organization (WHO)",
        url="https://www.who.int/news-room/fact-sheets/detail/ambient-(outdoor)-air-quality-and-health",
    ),
    "cpcb_aqi": SourceRef(
        title="National Air Quality Index (2014)", publisher="Central Pollution Control Board (CPCB), MoEFCC",
        url="https://app.cpcbccr.com/ccr_docs/About_AQI.pdf",
    ),
    "mohfw_air": SourceRef(
        title="Air pollution health advisories", publisher="Ministry of Health and Family Welfare (MoHFW)",
        url="https://ncdc.mohfw.gov.in/uploads/pdf/Air%20Pollution%20advisory%20and%20letter%20by%20Sec%20Health-2024.pdf",
    ),
    "ndma_heat": SourceRef(
        title="Guidelines for Preparation of Action Plan - Prevention and Management of Heat Wave (2019)",
        publisher="National Disaster Management Authority (NDMA)",
        url="https://ndma.gov.in/sites/default/files/PDF/Guidelines/heatwaveguidelines.pdf",
    ),
    "imd_criteria": SourceRef(title="Heat wave and cold wave criteria", publisher="India Meteorological Department (IMD)"),
    "who_heat": SourceRef(
        title="Heat and health (fact sheet)",
        publisher="World Health Organization (WHO)",
        url="https://www.who.int/news-room/fact-sheets/detail/climate-change-heat-and-health",
    ),
    "ndma_cold": SourceRef(
        title="Cold Wave Guidelines (2021)", publisher="National Disaster Management Authority (NDMA)",
        url="https://ndma.gov.in/sites/default/files/PDF/Guidelines/Guidelines-on-Cold-Wave-and-Frost.pdf",
    ),
    "who_uv": SourceRef(
        title="Global Solar UV Index: A Practical Guide (2002)",
        publisher="World Health Organization (WHO)",
        url="https://www.who.int/publications/i/item/9241590076",
    ),
    "gina_2024": SourceRef(
        title="Global Strategy for Asthma Management and Prevention (2024)",
        publisher="Global Initiative for Asthma (GINA)",
        url="https://ginasthma.org/reports/",
    ),
    "gold_2024": SourceRef(
        title="Global Strategy for Prevention, Diagnosis and Management of COPD (2024)",
        publisher="Global Initiative for Chronic Obstructive Lung Disease (GOLD)",
        url="https://goldcopd.org/2024-gold-report/",
    ),
    "wms_altitude": SourceRef(title="Clinical Practice Guidelines for Prevention and Treatment of Acute Altitude Illness (2019 update)", publisher="Wilderness Medical Society"),
    "cdc_altitude": SourceRef(
        title="CDC Yellow Book: High-Altitude Travel and Altitude Illness",
        publisher="US Centers for Disease Control and Prevention (CDC)",
        url="https://www.cdc.gov/yellow-book/hcp/environmental-hazards-risks/high-altitude-travel-and-altitude-illness.html",
    ),
    "ladakh_advisory": SourceRef(
        title="Advisory for tourists visiting Ladakh (acclimatisation)",
        publisher="UT Ladakh Department of Tourism / Health Department",
        url="https://tourism.ladakh.gov.in/advisory",
    ),
    "ncvbdc_vector": SourceRef(
        title="Dengue, malaria and chikungunya prevention",
        publisher="National Center for Vector Borne Diseases Control (NCVBDC, formerly NVBDCP), MoHFW",
        url="https://ncvbdc.mohfw.gov.in/",
    ),
    "who_dengue": SourceRef(
        title="Dengue and severe dengue (fact sheet, 2025)",
        publisher="World Health Organization (WHO)",
        url="https://www.who.int/news-room/fact-sheets/detail/dengue-and-severe-dengue",
    ),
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

# Phase 1 "Don't" texts per top factor (level Moderate or above), paraphrasing the same
# sources as FACTOR_ACTIONS. temperature_swing is OWN JUDGEMENT wording.
FACTOR_DONTS: Final[dict[str, tuple[str, str | None]]] = {
    "air_quality": ("Don't exercise hard outdoors while the air quality is poor.", "cpcb_aqi"),
    "heat": ("Don't go out in the midday sun without water and a head cover.", "ndma_heat"),
    "cold": ("Don't stay out in the early-morning or late-night cold without warm layers.", "ndma_cold"),
    "temperature_swing": ("Don't leave home without an extra layer for the evening.", None),
    "uv": ("Don't stay in direct midday sun without shade or sun protection.", "who_uv"),
    "altitude": ("Don't go higher if anyone feels unwell at altitude.", "wms_altitude"),
}
GENERAL_DONT: Final = "Don't ignore feeling unwell: contact a qualified healthcare professional."

TEMPLATE_NOTE: Final = "Showing standard advice based on the risk engine (AI-written advice is not available right now)."
