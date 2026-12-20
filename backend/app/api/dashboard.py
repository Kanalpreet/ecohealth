"""GET /dashboard/outlook: today's outlook for the family (Phase 4, docs/api-contract-phase4.md).

Deterministic (risk engine + app/services/proactive/config.py, no LLM). 409 without a home
location (like the other risk APIs), 503 without environmental data.
"""

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from app.api.risk import DATA_UNAVAILABLE, DISCLAIMER, EnvironmentDep, FamilyDep, HomeDep
from app.services.proactive.outlook import build_outlook
from app.services.proactive.rules import HouseholdMember

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


class Window(BaseModel):
    start: str  # local ISO time, e.g. 2026-12-09T07:00+05:30
    end: str
    reason: str


class MemberOutlook(BaseModel):
    member_id: str
    name: str | None
    date: str
    best: list[Window]
    avoid: list[Window]


class Grap(BaseModel):
    stage: int  # 0 = no stage
    label: str
    note: str
    aqi_24h: int


class OpenWindow(BaseModel):
    start: str
    end: str


class Ventilation(BaseModel):
    advice: str
    open_windows: list[OpenWindow]


class Season(BaseModel):
    key: str
    title: str
    tips: list[str]
    source_ids: list[str]


class DataPoint(BaseModel):
    metric: str
    value: float
    unit: str
    source: str
    station_or_model: str
    distance_km: float | None
    as_of: str


class Outlook(BaseModel):
    disclaimer: str
    timezone: str
    generated_at: str
    members: list[MemberOutlook]
    grap: Grap | None
    ventilation: Ventilation | None
    season: Season
    data: list[DataPoint]


@router.get("/outlook", response_model=Outlook)
async def outlook(members: FamilyDep, home: HomeDep, environment: EnvironmentDep) -> Outlook:
    snapshot = await environment.get_snapshot(home.latitude, home.longitude)
    if snapshot.weather is None and snapshot.air_quality is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=DATA_UNAVAILABLE)
    household = [HouseholdMember(id=m.id, name=m.profile.name, profile=m.profile, routines=m.routines) for m in members]
    data = build_outlook(household, snapshot, home.timezone, home.latitude, home.longitude, datetime.now(UTC))
    for m in data["members"]:
        m["member_id"] = str(m["member_id"])
    return Outlook(disclaimer=DISCLAIMER, **data)
