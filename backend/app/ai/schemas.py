"""Advice shapes shared by the template fallback (A1) and the LLM workflow (A3).

Two layers:
- LLM output (AdviceDraft): what a model may write. It refers to members by LABEL only
  and has NO level or score field: the model cannot produce or change them.
- API output (FamilyAdvice / TripAdvice): built in code. Levels, scores and top factors
  are copied from the risk engine; member labels are mapped back to member ids.
See docs/api-contract-advice.md.
"""

import uuid
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field

from app.services.risk.risk_config import FactorName, LevelName

MIN_ACTIONS = 2
MAX_ACTIONS = 5
MAX_ACTION_LENGTH = 200
MIN_DOS, MAX_DOS = 2, 4  # Phase 1: short "Do" list per member
MIN_DONTS, MAX_DONTS = 1, 3  # Phase 1: short "Don't" list per member
MAX_WHY_LENGTH = 600
MAX_SUMMARY_LENGTH = 600

AdviceStatus = Literal["ready", "generating", "unavailable"]
AdviceSource = Literal["ai", "template"]


class SourceRef(BaseModel):
    title: str
    publisher: str
    url: str | None = None  # None until a verified URL is recorded for the source


# ---- What an LLM writes (validated with app.ai.llm.ainvoke_structured) ----


class MemberAdviceDraft(BaseModel):
    label: str = Field(max_length=40, description="The member label exactly as given in the context, e.g. 'Member 1'.")
    actions: list[str] = Field(min_length=MIN_ACTIONS, max_length=MAX_ACTIONS)
    dos: list[str] = Field(min_length=MIN_DOS, max_length=MAX_DOS, description="2-4 short things to do, each starting with a verb.")
    donts: list[str] = Field(min_length=MIN_DONTS, max_length=MAX_DONTS, description="1-3 short things to avoid, each starting with \"Don't\" or \"Avoid\".")
    why: str = Field(min_length=10, max_length=MAX_WHY_LENGTH)
    source_ids: list[str] = Field(default_factory=list, max_length=5, description="Ids of the approved sources used.")


class AdviceDraft(BaseModel):
    summary: str = Field(min_length=10, max_length=MAX_SUMMARY_LENGTH)
    members: list[MemberAdviceDraft] = Field(min_length=1, max_length=10)


# ---- What the API returns ----


class BestTime(BaseModel):
    """Phase 2: a good time to go out today (from find_safe_hours, deterministic)."""

    start: AwareDatetime  # UTC
    end: AwareDatetime  # UTC, exclusive
    reason: str


class Measurement(BaseModel):
    metric: str
    value: float
    unit: str
    source: str  # data provider id, e.g. "open-meteo-air-quality"
    as_of: AwareDatetime | None


class FactorItem(BaseModel):
    factor: str
    value: float | None
    unit: str | None
    contribution_pct: float | None


class MemberFactors(BaseModel):
    member_id: uuid.UUID
    profile: list[str] = Field(default_factory=list)  # e.g. "Asthma", "older adult"
    factors: list[FactorItem]


class Evidence(BaseModel):
    claim: str
    kind: Literal["measured", "forecast", "guidance"]
    source_ids: list[str]


class ExplanationSource(BaseModel):
    id: str
    kind: Literal["health", "data"]
    title: str
    publisher: str
    url: str | None = None


class Freshness(BaseModel):
    provider: str
    source: Literal["live", "cache", "stale"]
    fetched_at: AwareDatetime
    place: str | None = None


class Explanation(BaseModel):
    """Phase 2: how the advice was reached, built in code from the tool results."""

    measurements: list[Measurement] = Field(default_factory=list)
    member_factors: list[MemberFactors] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    sources: list[ExplanationSource] = Field(default_factory=list)
    data_freshness: list[Freshness] = Field(default_factory=list)
    uncertainty: list[str] = Field(default_factory=list)


class MemberAdviceCard(BaseModel):
    member_id: uuid.UUID
    relation: str  # the pseudonym label, e.g. "Father" or "Member 2"; the UI shows the real name by member_id
    level: LevelName | None  # from the risk engine, never from an LLM
    score: int | None  # from the risk engine
    top_factors: list[FactorName]  # from the risk engine
    actions: list[str] = Field(min_length=MIN_ACTIONS, max_length=MAX_ACTIONS)
    # Phase 1. Empty only in advice stored before Phase 1 (new advice always has 2-4 / 1-3).
    dos: list[str] = Field(default_factory=list, max_length=MAX_DOS)
    donts: list[str] = Field(default_factory=list, max_length=MAX_DONTS)
    why: str
    sources: list[SourceRef]
    best_time: list[BestTime] = Field(default_factory=list)  # Phase 2; [] for trips and older advice


class FamilyAdvice(BaseModel):
    id: uuid.UUID | None = None  # set when stored (A3)
    status: AdviceStatus
    source: AdviceSource
    summary: str
    members: list[MemberAdviceCard]
    generated_at: AwareDatetime
    valid_until: AwareDatetime
    disclaimer: str
    prompt_version: str | None  # None for template advice
    engine_version: str
    template_version: str
    notes: list[str] = Field(default_factory=list)  # e.g. missing data, "AI unavailable, showing template advice"
    run_id: uuid.UUID | None = None  # Phase 2: the agent run that produced it (None for older advice)
    explanation: Explanation | None = None  # Phase 2


class TripAdvice(FamilyAdvice):
    trip_id: uuid.UUID
    plan_version: str
