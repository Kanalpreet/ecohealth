"""Every number, window and text template of Phase 4 (hourly alerts and today's outlook).

Deterministic configuration only: no LLM decides any trigger, threshold or window.
Thresholds that are not defined here come from the risk engine (risk_config.py).
"""

from typing import Final

from app.services.risk import risk_config as rcfg

# ---- Hourly job ----
LOOKAHEAD_HOURS: Final = 12  # risk engine run per member for the next 12 hours
AIR_BAD_WITHIN_HOURS: Final = 3  # "air turns bad in the next 3 h"
ROUTINE_WITHIN_HOURS: Final = 2  # "routine starts within the next 2 h"
LEVEL_RISE_STEPS: Final = 2  # member level rises by >= 2 steps vs the morning
MORNING_REFERENCE_HOUR: Final = 8  # local hour used as "the morning" level
HIGH_LEVEL: Final = "High"
AI_SENTENCE_LEVELS: Final = ("Very High", "Dangerous")  # only these get an optional AI sentence
DEDUPE_PREFIX: Final = "hourly"  # every hourly-job dedupe key starts with this (daily cap counts them)

# CPCB AQI category upper bounds (risk_config.AQI_CATEGORIES): Satisfactory <= 100, Poor > 200.
AQI_GOOD_MAX: Final = 100.0  # Good or Satisfactory
AQI_BAD_ABOVE: Final = 200.0  # Poor, Very poor, Severe
# AQI category -> alert level when the alert is about the air itself (CPCB health statements:
# Poor = breathing discomfort on prolonged exposure, Very poor = respiratory illness on
# prolonged exposure, Severe = affects healthy people). Design choice.
AQI_ALERT_LEVEL: Final = {"Poor": "High", "Very poor": "Very High", "Severe": "Dangerous"}

# Heat / cold thresholds: taken from the risk engine config (same sources, IMD / NDMA).
HEAT_ALERT_METRIC_C: Final = rcfg.HEAT_SUBSCORE_BREAKPOINTS[2][0]  # 39 °C ~ IMD heat-wave criterion (plains)
COLD_ALERT_TEMP_C: Final = rcfg.COLD_SUBSCORE_BREAKPOINTS[4][0]  # 4 °C = IMD cold-wave criterion (plains)

# Day parts (local hour ranges): one alert per rule + member + day part at most.
DAY_PARTS: Final = (("night", 0, 5), ("morning", 5, 12), ("afternoon", 12, 17), ("evening", 17, 22), ("night", 22, 24))

ACTION_URLS: Final = {"air": "/dashboard", "weather": "/dashboard", "family": "/family", "routine": "/family"}


def day_part(hour: int) -> str:
    for name, start, end in DAY_PARTS:
        if start <= hour < end:
            return name
    return "night"


# ---- Today's outlook: GRAP (Delhi-NCR only) ----
# Bounding box around the National Capital Region (Delhi and the NCR districts of Haryana,
# Uttar Pradesh and Rajasthan). Approximate on purpose (design choice).
NCR_BBOX: Final = {"lat_min": 27.6, "lat_max": 29.6, "lon_min": 76.0, "lon_max": 78.3}
# CAQM GRAP schedule: stages are tied to the CPCB AQI category (daily AQI).
# Stage I 'Poor' 201-300, Stage II 'Very Poor' 301-400, Stage III 'Severe' 401-450,
# Stage IV 'Severe+' > 450 (CAQM GRAP orders; checked 2026-12, see docs/api-contract-phase4.md).
GRAP_STAGES: Final = (  # (AQI above, stage, label)
    (450.0, 4, "Stage IV: Severe+ air quality (AQI above 450)"),
    (400.0, 3, "Stage III: Severe air quality (AQI 401-450)"),
    (300.0, 2, "Stage II: Very Poor air quality (AQI 301-400)"),
    (200.0, 1, "Stage I: Poor air quality (AQI 201-300)"),
)
GRAP_NONE_LABEL: Final = "No GRAP stage (AQI 200 or below)"
GRAP_NOTE: Final = "Derived from AQI; check CAQM for the official order."

# ---- Today's outlook: ventilation ----
VENTILATION_MAX_WINDOWS: Final = 2
VENTILATION_HOURS: Final = (6, 22)  # suggest airing only between 06:00 and 22:00 local
VENTILATION_CLOSED: Final = ("Keep windows closed: outdoor air is Poor or worse right now (AQI {aqi}). "
                             "Ventilate later when the air is Satisfactory or better.")
VENTILATION_OPEN: Final = "Outdoor air is Satisfactory or better at these hours: a good time to air your home."
VENTILATION_MODERATE: Final = ("Outdoor air is Moderately polluted and does not reach Satisfactory in the next "
                               "{hours} hours: keep airing short.")

# ---- Today's outlook: season (India, by month). Tips come from the knowledge cards named. ----
SEASONS: Final = {
    "winter_smog": {
        "months": (10, 11, 12, 1),
        "title": "Winter smog season",
        "tips": ["Check the AQI before morning walks; smog is often worst early and late in the day.",
                 "On Poor or worse days keep outdoor exercise short and keep windows closed.",
                 "People with asthma should keep their inhaler with them."],
        "sources": ["mohfw_air", "cpcb_aqi"],
    },
    "pleasant": {
        "months": (2, 3),
        "title": "Pleasant season",
        "tips": ["Good weeks for outdoor activity: still check the daily AQI.",
                 "Mornings can be cool: dress in layers for early walks."],
        "sources": ["cpcb_aqi", "ndma_cold"],
    },
    "summer_heat": {
        "months": (4, 5, 6),
        "title": "Summer heat season",
        "tips": ["Plan outdoor work and walks for early morning or evening.",
                 "Drink water often, even if you do not feel thirsty.",
                 "Check on children and older relatives during hot afternoons."],
        "sources": ["ndma_heat"],
    },
    "monsoon": {
        "months": (7, 8, 9),
        "title": "Monsoon: mosquito season",
        "tips": ["Empty standing water around the home every week.",
                 "Use mosquito nets and wear long sleeves at dawn and dusk.",
                 "See a doctor if a fever lasts more than a day or two."],
        "sources": ["ncvbdc_vector", "who_dengue"],
    },
}


def season_for(month: int) -> str:
    return next(key for key, s in SEASONS.items() if month in s["months"])
