"""GET /trips/{id}/plan response (docs/api-contract-trips-alerts.md, docs/travel.md).

The first fields are exactly what the frontend renders (plain string lists for warnings,
acclimatisation notes and the checklist; a flat hospital list). The *_details fields
and the rest are additions with the structure, sources and data basis behind them.
"""

import uuid
from datetime import date
from typing import Literal

from pydantic import AwareDatetime, BaseModel

from app.services.risk.risk_config import FactorName, LevelName

DataBasis = Literal["forecast", "seasonal_estimate", "unavailable"]
LevelBasis = Literal["full", "partial", "altitude_only", "no_data"]
AirStatus = Literal["forecast", "not_available_yet", "unavailable"]
Severity = Literal["info", "caution", "high"]


class PlanTravellerStop(BaseModel):
    position: int
    place: str
    level: LevelName | None  # worst daily level during the stay; None = nothing to score
    score: int | None
    top_factors: list[FactorName]
    worst_date: date | None
    level_basis: LevelBasis


class PlanTraveller(BaseModel):
    member_id: uuid.UUID
    name: str | None
    level: LevelName | None  # worst across stops
    score: int | None
    top_factors: list[FactorName]
    worst_stop_position: int | None
    level_basis: LevelBasis
    stops: list[PlanTravellerStop]


class PlanDay(BaseModel):
    date: date
    data_basis: DataBasis
    air_quality: AirStatus


class PlanAirQuality(BaseModel):
    status: AirStatus
    max_aqi: float | None
    category: str | None  # CPCB category of max_aqi
    note: str | None


class PlanWeather(BaseModel):
    min_c: float | None
    max_c: float | None
    max_uv: float | None  # forecast only
    estimate: bool  # temperatures (partly) from the seasonal estimate


class PlanStop(BaseModel):
    position: int
    place: str
    arrive_date: date
    leave_date: date
    elevation_m: float | None
    altitude_gain_m: float | None  # vs the previous stop
    nights: int
    level: LevelName | None  # worst traveller level at this stop
    score: int | None
    key_risks: list[str]
    data_basis: DataBasis
    days: list[PlanDay]
    air_quality: PlanAirQuality
    weather: PlanWeather
    missing_factors: list[FactorName]
    notes: list[str]


class PlanNight(BaseModel):
    date: date
    stop_position: int
    place: str
    sleeping_elevation_m: float | None
    gain_m: float | None


class PlanAltitudeFlag(BaseModel):
    code: str
    severity: Severity
    date: date
    stop_position: int
    message: str
    source: str


class PlanAltitude(BaseModel):
    risk_category: Literal["none", "low", "moderate", "high"]
    max_elevation_m: float | None
    max_sleeping_elevation_m: float | None
    baseline_elevation_m: float | None  # trip starting point; None = unknown (assumed low)
    nights: list[PlanNight]
    flags: list[PlanAltitudeFlag]


class PlanWarning(BaseModel):
    code: str
    severity: Severity
    message: str
    source: str
    member_ids: list[uuid.UUID]
    stop_position: int | None


class PlanChecklistItem(BaseModel):
    item: str
    category: str
    reasons: list[str]
    member_ids: list[uuid.UUID]  # empty = for everyone


class PlanHospital(BaseModel):
    name: str
    distance_km: float
    lat: float
    lon: float
    phone: str | None  # only when recorded in OpenStreetMap
    stop_position: int
    place: str


class PlanFreshness(BaseModel):
    stop_position: int
    provider: str
    source: Literal["live", "cache", "stale"]
    fetched_at: AwareDatetime


class PlanLeg(BaseModel):
    """Phase 1: one leg between consecutive stops (changes are "to minus from")."""

    from_name: str
    to_name: str
    altitude_change_m: float | None  # None if either elevation is unknown
    temp_change_c: float | None  # change of the daily maximum; None if unknown
    aqi_change: float | None  # change of the forecast max AQI; None if unknown (e.g. beyond the forecast)
    precautions: list[str]  # 1-3


class TripPlan(BaseModel):
    # ---- contract fields used by the frontend ----
    trip_id: uuid.UUID
    generated_at: AwareDatetime
    disclaimer: str
    travellers: list[PlanTraveller]
    stops: list[PlanStop]
    acclimatisation_notes: list[str]
    packing_checklist: list[str]
    warnings: list[str]
    hospitals: list[PlanHospital]
    # ---- additions ----
    plan_version: str
    engine_version: str
    data_basis: DataBasis
    notes: list[str]
    altitude: PlanAltitude
    warning_details: list[PlanWarning]
    checklist_details: list[PlanChecklistItem]
    hospital_notes: list[str]
    # True when the hospital lookup FAILED or was too slow for at least one stop (a retry
    # may find them); an empty list with False means nothing is recorded nearby.
    hospital_lookup_failed: bool = False
    data_freshness: list[PlanFreshness]
    attributions: list[str]
    legs: list[PlanLeg] = []  # Phase 1
