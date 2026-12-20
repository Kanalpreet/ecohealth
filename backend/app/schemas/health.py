"""Phase 1 response schemas: conditions list, climate profile, emergency card, places."""

import uuid
from typing import Literal

from pydantic import BaseModel

from app.schemas.user import EmergencyContactRead
from app.services.risk.conditions_config import ClimateFactor, Strength


class ConditionRead(BaseModel):
    code: str
    label: str
    climate_factors: list[ClimateFactor]


class ProfileFactor(BaseModel):
    factor: ClimateFactor
    strength: Strength
    note: str


class ProfileCondition(BaseModel):
    code: str
    label: str
    factors: list[ProfileFactor]


class ClimateProfile(BaseModel):
    member_id: uuid.UUID
    age_group: Literal["young child", "child", "adult", "older adult", "unknown"]
    conditions: list[ProfileCondition]
    not_climate_related: list[str]
    disclaimer: str


class EmergencyHospital(BaseModel):
    name: str
    distance_km: float
    lat: float
    lon: float
    phone: str | None


class EmergencyCard(BaseModel):
    hospitals: list[EmergencyHospital]
    # "found", "none_found" (the lookup worked; nothing recorded nearby), "unavailable" (the
    # lookup failed or timed out: NOT the same as none found) or "no_home".
    hospitals_status: Literal["found", "none_found", "unavailable", "no_home"]
    contacts: list[EmergencyContactRead]
    note: str


class PlaceResult(BaseModel):
    name: str
    state: str | None
    district: str | None
    country: Literal["IN"] = "IN"
    lat: float
    lon: float
    elevation_m: float | None
    kind: Literal["city", "place"]
