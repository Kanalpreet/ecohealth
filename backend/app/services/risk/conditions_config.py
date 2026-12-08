"""Climate-sensitive health conditions: which climate factors affect each, and how strongly.

Used by GET /conditions, the member climate profile and the risk engine
(risk_config.CONDITION_MULTIPLIERS is built from this table). Deterministic, no LLM.

Strength -> engine multiplier: low 1.1, medium 1.25, high 1.5 (design choice).
The five original codes (asthma, copd, heart_disease, diabetes, pregnancy) keep their
exact v1.x multipliers (sources in risk_config.py), so their scores do not change.

NEEDS MEDICAL REVIEW: every code added in Phase 1 (hypertension, kidney_disease,
allergies, arthritis, migraine, skin_condition, sinusitis), their factor strengths, the
strength -> multiplier mapping and the age-group adjustment are design choices that are
not taken from a published source. A doctor must review them before the user study.

"humidity" is shown in the climate profile but is not a separate engine factor: the
engine already counts humidity inside the heat index (NOAA), so it has no multiplier.
This module must not import risk_config (risk_config imports it).
"""

from typing import Final, Literal

ClimateFactor = Literal["heat", "cold", "humidity", "air_quality", "uv", "altitude", "temperature_swing"]
CLIMATE_FACTORS: Final[tuple[ClimateFactor, ...]] = (
    "heat", "cold", "humidity", "air_quality", "uv", "altitude", "temperature_swing",
)
Strength = Literal["low", "medium", "high"]
STRENGTH_ORDER: Final[tuple[Strength, ...]] = ("low", "medium", "high")

# NEEDS MEDICAL REVIEW (design choice).
STRENGTH_MULTIPLIER: Final[dict[Strength, float]] = {"low": 1.1, "medium": 1.25, "high": 1.5}
# Engine factors only (humidity is part of the heat index).
ENGINE_FACTORS: Final = ("air_quality", "heat", "cold", "temperature_swing", "uv", "altitude")


class ConditionSpec:
    __slots__ = ("code", "label", "factors", "multipliers", "needs_review")

    def __init__(
        self, code: str, label: str, factors: dict[ClimateFactor, Strength],
        multipliers: dict[str, float] | None = None, needs_review: bool = True,
    ) -> None:
        self.code = code
        self.label = label
        self.factors = factors
        # Explicit multipliers (original codes) win over the strength mapping.
        self.multipliers = multipliers
        self.needs_review = needs_review

    def engine_multipliers(self) -> dict[str, float]:
        if self.multipliers is not None:
            return dict(self.multipliers)
        return {f: STRENGTH_MULTIPLIER[s] for f, s in self.factors.items() if f in ENGINE_FACTORS}


CONDITIONS: Final[dict[str, ConditionSpec]] = {
    c.code: c
    for c in (
        # ---- original codes (multipliers from risk_config v1.x, sources there) ----
        ConditionSpec(
            "asthma", "Asthma",
            {"air_quality": "high", "cold": "medium", "temperature_swing": "medium", "humidity": "medium",
             "altitude": "medium", "heat": "low"},
            {"air_quality": 1.5, "heat": 1.1, "cold": 1.3, "temperature_swing": 1.2, "altitude": 1.2},
            needs_review=False,
        ),
        ConditionSpec(
            "copd", "COPD (chronic lung disease)",
            {"air_quality": "high", "cold": "high", "altitude": "high", "heat": "medium",
             "temperature_swing": "medium", "humidity": "medium"},
            {"air_quality": 1.6, "heat": 1.2, "cold": 1.4, "temperature_swing": 1.2, "altitude": 1.5},
            needs_review=False,
        ),
        ConditionSpec(
            "heart_disease", "Heart disease",
            {"heat": "high", "cold": "high", "air_quality": "high", "altitude": "high", "temperature_swing": "medium"},
            {"air_quality": 1.4, "heat": 1.4, "cold": 1.4, "temperature_swing": 1.2, "altitude": 1.4},
            needs_review=False,
        ),
        ConditionSpec(
            "diabetes", "Diabetes",
            {"heat": "medium", "humidity": "medium", "air_quality": "low", "cold": "low"},
            {"air_quality": 1.1, "heat": 1.3, "cold": 1.1},
            needs_review=False,
        ),
        ConditionSpec(
            "pregnancy", "Pregnancy",
            {"heat": "medium", "humidity": "medium", "air_quality": "medium", "altitude": "medium"},
            {"air_quality": 1.2, "heat": 1.3, "altitude": 1.3},
            needs_review=False,
        ),
        # ---- Phase 1 codes: NEEDS MEDICAL REVIEW ----
        ConditionSpec(
            "hypertension", "High blood pressure",
            {"heat": "medium", "cold": "medium", "air_quality": "medium", "altitude": "medium",
             "temperature_swing": "low"},
        ),
        ConditionSpec("kidney_disease", "Kidney disease", {"heat": "high", "humidity": "medium"}),
        ConditionSpec(
            "allergies", "Allergies (hay fever, dust)",
            {"air_quality": "medium", "humidity": "low", "temperature_swing": "low"},
        ),
        ConditionSpec(
            "arthritis", "Arthritis / joint pain",
            {"cold": "medium", "humidity": "medium", "temperature_swing": "medium"},
        ),
        ConditionSpec(
            "migraine", "Migraine",
            {"heat": "medium", "temperature_swing": "medium", "uv": "low", "humidity": "low"},
        ),
        ConditionSpec(
            "skin_condition", "Skin condition (eczema, psoriasis)",
            {"uv": "high", "heat": "medium", "humidity": "medium", "cold": "low"},
        ),
        ConditionSpec(
            "sinusitis", "Sinusitis",
            {"air_quality": "medium", "cold": "medium", "temperature_swing": "low", "humidity": "low"},
        ),
    )
}

# Short, non-diagnostic note per factor for the climate profile (NEEDS MEDICAL REVIEW wording).
FACTOR_NOTES: Final[dict[ClimateFactor, str]] = {
    "heat": "Hot days and a high heat index can make this harder to manage.",
    "cold": "Cold mornings and nights can make this harder to manage.",
    "humidity": "Very humid or very dry air can affect comfort with this.",
    "air_quality": "Polluted air (high AQI) can make this worse.",
    "uv": "Strong midday sun (high UV index) can affect this.",
    "altitude": "High places (above about 2,500 m) can affect this; only relevant when travelling.",
    "temperature_swing": "Big changes between day and night temperatures can affect this.",
}

# Age groups that move heat, cold and air-quality strengths one step up (mirrors the
# risk engine's age modifiers: young children, children and older adults).
# NEEDS MEDICAL REVIEW (design choice).
AGE_BUMP_GROUPS: Final = ("young child", "child", "older adult")
AGE_BUMP_FACTORS: Final[tuple[ClimateFactor, ...]] = ("heat", "cold", "air_quality")


def engine_multipliers() -> dict[str, dict[str, float]]:
    return {code: spec.engine_multipliers() for code, spec in CONDITIONS.items()}


def label_for(code: str) -> str:
    spec = CONDITIONS.get(code)
    return spec.label if spec else code.replace("_", " ").capitalize()
