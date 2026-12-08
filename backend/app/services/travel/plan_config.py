"""Every rule and threshold of the Trip Health Plan, with its source.

Deterministic Python only (no LLM). Values marked "OWN JUDGEMENT" are not taken from a
published source and MUST be reviewed by a doctor before the user study, like the
"design choice" values of the risk engine (docs/risk-engine.md). The scores themselves
come from the existing risk engine (app/services/risk, ENGINE_VERSION).

Change PLAN_VERSION whenever any value, text or rule here changes.
Wording rules: no medicine names except "inhaler", no doses, no diagnosis; medical
advice is limited to "see / ask a doctor".
"""

from typing import Final

# 1.1.0 (Phase 1): legs between stops; trek/high-altitude checklist items.
PLAN_VERSION: Final = "1.1.0"

DISCLAIMER: Final = (
    "EcoHealth is a risk-awareness prototype, not a diagnostic tool and not medical advice. "
    "Seasonal estimates are averages of past years, not forecasts, and the thresholds used are "
    "pending review by a doctor. Before high-altitude travel, and in an emergency or if you feel "
    "unwell, contact a qualified healthcare professional."
)

ATTRIBUTIONS: Final = (
    "Weather, air quality, elevation and historical data by Open-Meteo.com (CC BY 4.0; "
    "CAMS air quality, Copernicus DEM, ERA5 reanalysis).",
    "Hospital data © OpenStreetMap contributors (ODbL).",
)

# ---------------------------------------------------------------------------
# Environment per stop and date (docs/travel.md "Trip Health Plan")
# ---------------------------------------------------------------------------
# Open-Meteo forecast: 5 days of hourly data from 00:00 UTC today (environment-data.md).
FORECAST_DAYS: Final = 5
# A local calendar day counts as "forecast" when at least this many hourly weather
# points fall inside it (the first/last local day is only partly covered in IST).
# OWN JUDGEMENT (data-coverage rule, not medical).
FORECAST_MIN_HOURS_PER_DAY: Final = 18
# Seasonal estimate: a typical day is scored at two points, local 15:00 with the mean
# daily maximum and local 05:00 with the mean daily minimum (when the daily max/min
# usually occur). OWN JUDGEMENT (data modelling, not medical).
SEASONAL_MAX_LOCAL_HOUR: Final = 15
SEASONAL_MIN_LOCAL_HOUR: Final = 5
# Time budget for each provider call while building a plan (seconds).
PROVIDER_TIMEOUT_SECONDS: Final = 15.0

AIR_NOT_AVAILABLE_YET: Final = "Air quality forecast not available yet – will update closer to the trip."
AIR_UNAVAILABLE: Final = "Air quality data is temporarily unavailable for this stop."
ALL_DATA_UNAVAILABLE: Final = (
    "Weather and air-quality data are not available for this trip right now, so risk levels are "
    "based on altitude only. Altitude advice, warnings, the packing list and hospitals are still shown."
)
SEASONAL_NOTE: Final = (
    "Dates beyond the 5-day forecast use a seasonal estimate: the average of the same calendar days "
    "over the last 5 years (Open-Meteo historical data). UV and air quality are not part of the estimate."
)

# ---------------------------------------------------------------------------
# Altitude. Source: Luks A.M. et al., Wilderness Medical Society Clinical Practice
# Guidelines for the Prevention and Treatment of Acute Altitude Illness: 2019 Update
# (Wilderness Environ Med 2019;30(4S):S3-S18), "WMS 2019"; CDC Yellow Book 2024,
# "High-Elevation Travel & Altitude Illness".
# ---------------------------------------------------------------------------
SOURCE_WMS: Final = "Wilderness Medical Society altitude illness guidelines (Luks et al., 2019 update)"
SOURCE_CDC_ALTITUDE: Final = "CDC Yellow Book 2024: High-Elevation Travel & Altitude Illness"
SOURCE_LADAKH: Final = (
    "UT Ladakh Department of Tourism / Health Department advisory for tourists "
    "(complete rest for the first 48 hours after arriving in Leh)"
)

ALTITUDE_RISK_START_M: Final = 2500.0  # WMS 2019 / CDC: altitude illness risk above ~2,500 m
# WMS 2019 risk table: ascending to > 2,800 m in one day = moderate risk (no AMS history).
ONE_DAY_MODERATE_M: Final = 2800.0
# WMS 2019 risk table: ascending to > 3,500 m in one day = high risk.
ONE_DAY_HIGH_M: Final = 3500.0
# WMS 2019: above 3,000 m, do not increase sleeping elevation by more than 500 m per day.
STAGED_ASCENT_ABOVE_M: Final = 3000.0
MAX_DAILY_SLEEP_GAIN_M: Final = 500.0
# WMS 2019: a rest day (no gain in sleeping elevation) every 3-4 days. We flag the 4th
# consecutive ascent day above 3,000 m.
MAX_ASCENT_DAYS_WITHOUT_REST: Final = 3
# A night counts as an "ascent day" when the sleeping elevation rises by at least this
# much (smaller changes are within elevation-data noise). OWN JUDGEMENT.
ASCENT_DAY_MIN_GAIN_M: Final = 100.0
# Sleeping at >= 3,000 m straight from below 2,500 m (e.g. flying into Leh) is treated as
# HIGH risk. OWN JUDGEMENT anchored on WMS 2019 (the 3,000 m / 500 m-per-day rule) and
# the Ladakh advisory; WMS itself puts the one-day high-risk line at 3,500 m.
DIRECT_ARRIVAL_HIGH_RISK_M: Final = 3000.0

# Ladakh 48-hour rule: arriving in Leh from low altitude -> rest 48 hours before going higher.
LEH_LAT: Final = 34.1526
LEH_LON: Final = 77.5771
LEH_RADIUS_KM: Final = 25.0  # Leh town and airport. OWN JUDGEMENT (geographic match only).
LEH_REST_DAYS: Final = 2  # 48 hours

NOTE_LEH_REST: Final = "Rest 48 hours in Leh before going higher."
NOTE_STAGED_ASCENT: Final = (
    "Above 3,000 m, try not to raise your sleeping elevation by more than about 500 m per day, "
    "and plan a rest day every 3–4 days."
)
NOTE_SYMPTOMS: Final = (
    "Learn the signs of altitude illness (headache, nausea, tiredness, dizziness, poor sleep). "
    "If anyone feels unwell, do not go higher and get medical advice promptly."
)  # OWN JUDGEMENT wording (WMS 2019: do not ascend with symptoms) - medical review

# ---------------------------------------------------------------------------
# Warnings
# ---------------------------------------------------------------------------
# Doctor check-up before high-altitude travel (any stop above ALTITUDE_RISK_START_M).
# Sources: CDC Yellow Book 2024 (travellers with heart or lung disease, or who are
# pregnant, should get medical advice before high-elevation travel); WMS 2019; the UT
# Ladakh advisory (people with heart, lung or blood-pressure problems should consult a
# doctor before travelling). Age 65+: OWN JUDGEMENT (older adults are a vulnerable group
# in the risk engine's sources; not a WMS criterion).
DOCTOR_CHECK_CONDITIONS: Final[dict[str, str]] = {
    "heart_disease": "heart disease",
    "copd": "COPD",
    "asthma": "asthma",
    "pregnancy": "pregnancy",
}
DOCTOR_CHECK_MIN_AGE: Final = 65
SOURCE_DOCTOR_CHECK: Final = f"{SOURCE_CDC_ALTITUDE}; {SOURCE_WMS}; {SOURCE_LADAKH}"

# Heat: IMD heat-wave criterion for the plains (daily maximum >= 40 °C); advice from the
# NDMA Guidelines for Preparation of Action Plan - Prevention and Management of Heat
# Wave (2019): drink water often, avoid the sun between 12 noon and 3 pm.
HEAT_WARNING_MAX_C: Final = 40.0
SOURCE_HEAT: Final = "IMD heat-wave criteria; NDMA Heat Wave Action Plan Guidelines (2019)"

# Cold nights: IMD cold-wave criterion for hill stations (daily minimum <= 0 °C); NDMA
# National Guidelines on Cold Wave (2021): wear several layers of warm clothes.
COLD_NIGHT_MIN_C: Final = 0.0
SOURCE_COLD: Final = "IMD cold-wave criteria; NDMA Cold Wave Guidelines (2021)"
# Without temperature data, nights at or above this sleeping elevation are flagged as
# probably cold. OWN JUDGEMENT.
COLD_NIGHT_ALTITUDE_M: Final = 3000.0

# Air quality: CPCB National AQI "Poor" starts at 201 (same breakpoints as the risk engine).
# N95 masks for outdoor time: MoHFW (India) advisories on air pollution and health.
POOR_AIR_AQI: Final = 201.0
SOURCE_AIR: Final = "CPCB National Air Quality Index (2014); MoHFW air pollution health advisories"

# Mosquito-borne diseases (dengue, malaria): transmission rises in the monsoon and
# post-monsoon months. Source: National Center for Vector Borne Diseases Control (NCVBDC,
# formerly NVBDCP), MoHFW. Region boxes, months and the elevation cut-off are a
# simplified, static table: OWN JUDGEMENT, needs medical/public-health review.
# Each row: (region name, (lat_min, lat_max, lon_min, lon_max), months, below elevation m)
MOSQUITO_SEASONS: Final[tuple[tuple[str, tuple[float, float, float, float], tuple[int, ...], float], ...]] = (
    ("India", (6.5, 35.7, 68.0, 97.5), (6, 7, 8, 9, 10, 11), 2000.0),
)
SOURCE_MOSQUITO: Final = "NCVBDC (formerly NVBDCP), MoHFW: dengue and malaria seasonality"

# Approved-source ids (app.ai.fallback_config.SOURCES, and the knowledge cards' source_id)
# behind each source text above. Metadata for the AI layer and citations only: the plan
# itself does not read it, so its output and PLAN_VERSION are unchanged (go A2).
SOURCE_IDS: Final[dict[str, tuple[str, ...]]] = {
    SOURCE_WMS: ("wms_altitude",),
    SOURCE_CDC_ALTITUDE: ("cdc_altitude",),
    SOURCE_LADAKH: ("ladakh_advisory",),
    SOURCE_DOCTOR_CHECK: ("cdc_altitude", "wms_altitude", "ladakh_advisory"),
    SOURCE_HEAT: ("imd_criteria", "ndma_heat"),
    SOURCE_COLD: ("imd_criteria", "ndma_cold"),
    SOURCE_AIR: ("cpcb_aqi", "mohfw_air"),
    SOURCE_MOSQUITO: ("ncvbdc_vector",),
}

# ---------------------------------------------------------------------------
# Packing checklist (item text, category). Texts are shown as-is and must be unique.
# ---------------------------------------------------------------------------
ITEM_WATER = "Reusable water bottle"
ITEM_CONTACTS = "Emergency contacts and each traveller's health details on paper"  # OWN JUDGEMENT
ITEM_MEDICINES = "Your regular medicines and prescriptions"
ITEM_INHALER = "Inhaler and a spare"
ITEM_OXIMETER = "Pulse oximeter"
ITEM_WARM = "Warm layers (jacket, gloves, cap)"
ITEM_SUNSCREEN = "Sunscreen SPF 50"
ITEM_SUNGLASSES = "Sunglasses with UV protection"
ITEM_ORS = "ORS sachets"
ITEM_HAT = "Hat or cap"
ITEM_COTTON = "Light, loose cotton clothes"
ITEM_REPELLENT = "Mosquito repellent"
ITEM_LONG_SLEEVES = "Long-sleeved clothes for evenings"
ITEM_N95 = "N95 masks"
ITEM_FIRST_AID = "First-aid kit"

BASE_ITEMS: Final = (ITEM_WATER, ITEM_CONTACTS)  # OWN JUDGEMENT
# Altitude list from the team's travel brief (CDC Yellow Book 2024: sun protection and
# cold at altitude; pulse oximeter: OWN JUDGEMENT, not a WMS requirement).
ALTITUDE_ITEMS: Final = (ITEM_OXIMETER, ITEM_WARM, ITEM_SUNSCREEN, ITEM_SUNGLASSES, ITEM_ORS, ITEM_WATER)
INHALER_CONDITIONS: Final = ("asthma", "copd")  # GINA 2024 / GOLD 2024: carry reliever inhaler
# NDMA heat-wave do's: light-coloured loose cotton clothes, cover the head, ORS.
HEAT_ITEMS: Final = (ITEM_HAT, ITEM_COTTON, ITEM_ORS, ITEM_SUNSCREEN, ITEM_WATER)
HOT_DAY_MAX_C: Final = 35.0  # heat items from this daily maximum. OWN JUDGEMENT
COLD_ITEMS_MIN_C: Final = 5.0  # warm layers from this nightly minimum. OWN JUDGEMENT
COLD_ITEMS: Final = (ITEM_WARM,)
# WHO Global Solar UV Index guide: Very high (8+) -> extra protection.
HIGH_UV_INDEX: Final = 8.0
UV_ITEMS: Final = (ITEM_SUNSCREEN, ITEM_SUNGLASSES, ITEM_HAT)
MOSQUITO_ITEMS: Final = (ITEM_REPELLENT, ITEM_LONG_SLEEVES)  # NCVBDC personal protection
AIR_ITEMS: Final = (ITEM_N95,)
# Phase 1 trek / high-altitude items. OWN JUDGEMENT, NEEDS MEDICAL REVIEW.
ITEM_OXYGEN = "Portable oxygen can (for emergencies at high altitude)"
ITEM_EXTRA_WATER = "Extra water (a spare bottle or hydration pack)"
ITEM_SNACKS = "Energy snacks (nuts, dry fruit, energy bars)"
ITEM_RAIN = "Rain gear (rain jacket or poncho, waterproof bag cover)"
TREK_ITEMS: Final = (ITEM_FIRST_AID, ITEM_EXTRA_WATER, ITEM_SNACKS, ITEM_WARM)
OXYGEN_FROM_ELEVATION_M: Final = 3500.0  # NEEDS MEDICAL REVIEW (CDC/WMS: "very high" altitude starts here)
OXYGEN_ITEMS: Final = (ITEM_OXYGEN,)
# IMD: the southwest monsoon season is June to September. Rain gear for treks and
# high-altitude trips with any day in these months.
MONSOON_MONTHS: Final = frozenset({6, 7, 8, 9})
RAIN_ITEMS: Final = (ITEM_RAIN,)
BEACH_ITEMS: Final = (ITEM_SUNSCREEN, ITEM_HAT, ITEM_WATER)

# Risk factor -> label shown as a stop's key risk.
FACTOR_LABELS: Final[dict[str, str]] = {
    "air_quality": "Air quality",
    "heat": "Heat",
    "cold": "Cold",
    "temperature_swing": "Temperature swing",
    "uv": "UV",
    "altitude": "Altitude",
}
KEY_RISKS_MAX: Final = 3

# ---------------------------------------------------------------------------
# Legs between consecutive stops (Phase 1). Deterministic precautions, 1-3 per leg.
# Thresholds are OWN JUDGEMENT and NEED MEDICAL REVIEW. Altitude wording paraphrases
# WMS 2019 (gradual ascent); heat/cold/air wording the same sources as FACTOR_ACTIONS.
# ---------------------------------------------------------------------------
LEG_MAX_PRECAUTIONS: Final = 3
LEG_BIG_CLIMB_M: Final = 1000.0  # climb of this much or more to a stop at/above HIGH_ALTITUDE_M
LEG_HIGH_ALTITUDE_M: Final = 2500.0
LEG_VERY_HIGH_ALTITUDE_M: Final = 3500.0
LEG_TEMP_CHANGE_C: Final = 8.0  # change of daily maximum temperature
LEG_AQI_RISE: Final = 100.0
LEG_POOR_AQI: Final = 200.0  # CPCB "Poor" starts above 200
LEG_CLIMB_TEXT: Final = "You climb about {m} m: go up slowly and rest on arrival before going higher."
LEG_VERY_HIGH_TEXT: Final = "Above 3,500 m: take it easy on the first day and do not go higher if anyone feels unwell."
LEG_COLDER_TEXT: Final = "About {c} °C colder by day: keep warm layers within reach."
LEG_WARMER_TEXT: Final = "About {c} °C warmer by day: drink water regularly and wear light clothes."
LEG_AIR_TEXT: Final = "Air quality is worse here: limit hard outdoor activity."
LEG_DEFAULT_TEXT: Final = "Carry water and take breaks on the way."
