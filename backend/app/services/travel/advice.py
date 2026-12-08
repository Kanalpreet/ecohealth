"""Trip warnings (plan_config.py): doctor check-up, heat, cold nights, poor air, mosquito season.

Pure functions. Never diagnoses, never names medicines; medical advice is limited to
"see a doctor". Each warning names its rule (code) and source.
"""

import uuid
from dataclasses import dataclass, field
from typing import Literal

from app.services.risk import factors as fx
from app.services.travel import plan_config as cfg
from app.services.travel.models import StopConditions, TravellerInput

Severity = Literal["info", "caution", "high"]


@dataclass(frozen=True)
class TripWarning:
    code: str
    severity: Severity
    message: str
    source: str
    member_ids: list[uuid.UUID] = field(default_factory=list)
    stop_position: int | None = None


def _name(traveller: TravellerInput) -> str:
    return traveller.profile.name or "A traveller"


def _names(travellers: list[TravellerInput]) -> str:
    names = [_name(t) for t in travellers]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def doctor_checkup_reasons(traveller: TravellerInput) -> list[str]:
    reasons = [label for code, label in cfg.DOCTOR_CHECK_CONDITIONS.items() if code in traveller.profile.conditions]
    if traveller.profile.age is not None and traveller.profile.age >= cfg.DOCTOR_CHECK_MIN_AGE:
        reasons.append(f"age {cfg.DOCTOR_CHECK_MIN_AGE}+")
    return reasons


def heat_vulnerable(traveller: TravellerInput) -> bool:
    """Travellers whose heat weight or age modifier is raised in the risk engine."""
    multipliers, _ = fx.condition_multipliers(traveller.profile.conditions)
    return multipliers["heat"] > 1.0 or fx.age_modifier(traveller.profile.age) > 1.0


def _temp(value: float) -> str:
    return f"{round(value)} °C"


def build_warnings(
    travellers: list[TravellerInput], stops: list[StopConditions], high_altitude: bool
) -> list[TripWarning]:
    out: list[TripWarning] = []

    if high_altitude:
        for t in travellers:
            reasons = doctor_checkup_reasons(t)
            if reasons:
                out.append(TripWarning(
                    "doctor_checkup_altitude", "high",
                    f"{_name(t)}: a doctor's check-up is recommended before this high-altitude trip "
                    f"({', '.join(reasons)}).",
                    cfg.SOURCE_DOCTOR_CHECK, [t.member_id],
                ))

    vulnerable = [t for t in travellers if heat_vulnerable(t)]
    for s in stops:
        estimate = ", seasonal estimate" if s.estimate else ""
        if s.max_c is not None and s.max_c >= cfg.HEAT_WARNING_MAX_C:
            extra = f" This matters especially for {_names(vulnerable)}." if vulnerable else ""
            out.append(TripWarning(
                "heat", "high",
                f"{s.place}: very hot days expected (up to {_temp(s.max_c)}{estimate}). Drink water often and "
                f"avoid the sun between 12 noon and 3 pm.{extra}",
                cfg.SOURCE_HEAT, [t.member_id for t in vulnerable], s.position,
            ))
        if s.sleeps_here and s.min_c is not None and s.min_c <= cfg.COLD_NIGHT_MIN_C:
            out.append(TripWarning(
                "cold_nights", "caution",
                f"{s.place}: cold nights expected (down to {_temp(s.min_c)}{estimate}). Pack warm layers and keep "
                "warm at night.",
                cfg.SOURCE_COLD, [], s.position,
            ))
        elif (s.sleeps_here and s.min_c is None and s.elevation_m is not None
              and s.elevation_m >= cfg.COLD_NIGHT_ALTITUDE_M):
            out.append(TripWarning(
                "cold_nights", "caution",
                f"{s.place}: nights at high altitude are often cold. Pack warm layers.",
                "OWN JUDGEMENT (no temperature data)", [], s.position,
            ))
        if s.max_aqi is not None and s.max_aqi >= cfg.POOR_AIR_AQI:
            out.append(TripWarning(
                "poor_air", "high",
                f"{s.place}: air quality forecast is {fx.aqi_category(s.max_aqi)} (AQI up to {round(s.max_aqi)}). "
                "Limit outdoor exertion and wear an N95 mask outdoors.",
                cfg.SOURCE_AIR, [], s.position,
            ))
        if s.mosquito_region is not None:
            out.append(TripWarning(
                "mosquito_season", "caution",
                f"{s.place}: your dates fall in the monsoon/post-monsoon season, when dengue and malaria spread "
                "more. Use mosquito repellent and cover arms and legs, especially at dawn and dusk.",
                cfg.SOURCE_MOSQUITO, [], s.position,
            ))
    return out
