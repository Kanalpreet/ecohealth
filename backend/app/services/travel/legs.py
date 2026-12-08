"""Legs between consecutive trip stops (Phase 1): what changes and 1-3 precautions.

Pure function over the plan's per-stop summaries (StopConditions). Changes are
"to minus from"; a change is None when either side is unknown. Thresholds and texts
live in plan_config.py (OWN JUDGEMENT, NEEDS MEDICAL REVIEW).
"""

from dataclasses import dataclass, field

from app.services.travel import plan_config as cfg
from app.services.travel.models import StopConditions


@dataclass
class Leg:
    from_name: str
    to_name: str
    altitude_change_m: float | None
    temp_change_c: float | None
    aqi_change: float | None
    precautions: list[str] = field(default_factory=list)


def _diff(a: float | None, b: float | None, digits: int = 0) -> float | None:
    if a is None or b is None:
        return None
    return round(b - a, digits) if digits else float(round(b - a))


def _precautions(to: StopConditions, altitude: float | None, temp: float | None, aqi: float | None) -> list[str]:
    out: list[str] = []
    high = to.elevation_m is not None and to.elevation_m >= cfg.LEG_HIGH_ALTITUDE_M
    if altitude is not None and altitude >= cfg.LEG_BIG_CLIMB_M and high:
        out.append(cfg.LEG_CLIMB_TEXT.format(m=f"{round(altitude, -2):,.0f}"))
    if to.elevation_m is not None and to.elevation_m >= cfg.LEG_VERY_HIGH_ALTITUDE_M and (altitude or 0) > 0:
        out.append(cfg.LEG_VERY_HIGH_TEXT)
    if temp is not None and temp <= -cfg.LEG_TEMP_CHANGE_C:
        out.append(cfg.LEG_COLDER_TEXT.format(c=round(abs(temp))))
    elif temp is not None and temp >= cfg.LEG_TEMP_CHANGE_C:
        out.append(cfg.LEG_WARMER_TEXT.format(c=round(temp)))
    if (aqi is not None and aqi >= cfg.LEG_AQI_RISE) or (to.max_aqi is not None and to.max_aqi > cfg.LEG_POOR_AQI):
        out.append(cfg.LEG_AIR_TEXT)
    if not out:
        out.append(cfg.LEG_DEFAULT_TEXT)
    return out[: cfg.LEG_MAX_PRECAUTIONS]


def build_legs(stops: list[StopConditions]) -> list[Leg]:
    legs: list[Leg] = []
    for a, b in zip(stops, stops[1:], strict=False):
        altitude = _diff(a.elevation_m, b.elevation_m)
        temp = _diff(a.max_c, b.max_c, 1)
        aqi = _diff(a.max_aqi, b.max_aqi)
        legs.append(Leg(a.place, b.place, altitude, temp, aqi, _precautions(b, altitude, temp, aqi)))
    return legs
