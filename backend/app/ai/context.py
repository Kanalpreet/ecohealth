"""Build the pseudonymised context that is the ONLY thing an LLM (or Langfuse) sees.

Sent: relation label ("Father", or "Member 2" when no relation is known), age, approved
condition codes, sensitivity, routine summaries, the city/area NAME, the risk engine's
levels / scores / top factors, environment values, trip stops by place name.

Never sent: names, emails, phone numbers, user or member ids, exact coordinates,
addresses, trip names (free text). Free text that is sent (routine activities, trip
warnings) has every known name replaced by its label first.

PseudonymMap keeps label <-> member_id in code, so the LLM's answer (which only knows
labels) can be mapped back to real members. The map itself never leaves the server.
"""

import json
import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.ai.errors import PrivacyViolation
from app.services.risk import RiskAssessment, RoutineCheck
from app.services.risk.risk_config import CONDITION_MULTIPLIERS

# Environment values the LLM may see (all from RiskAssessment.inputs). Anything else in
# inputs is dropped, so a future input field can never leak by accident.
ENVIRONMENT_KEYS: tuple[str, ...] = (
    "aqi", "aqi_category", "aqi_dominant", "aqi_basis", "pm2_5", "pm10",
    "temperature_c", "relative_humidity_pct", "heat_metric_c", "heat_basis",
    "uv_index", "temperature_swing_c", "weather_basis", "elevation_m",
)
APPROVED_CONDITIONS = frozenset(c for c in CONDITION_MULTIPLIERS if c != "none")
MAX_AREA_LENGTH = 80
MAX_FREE_TEXT_LENGTH = 200
MAX_ACTIVITY_LENGTH = 120
FLOAT_DECIMALS = 2  # nothing with 3+ decimals is emitted, so coordinates cannot hide in values

_UUID_RE = re.compile(r"\b[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}\b", re.IGNORECASE)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE_CANDIDATE_RE = re.compile(r"(?<![\w.:-])\+?\d[\d\s()-]{8,}\d(?![\w.:-])")
_ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
MIN_PHONE_DIGITS = 10
_PRECISE_NUMBER_RE = re.compile(r"-?\d{1,3}\.\d{3,}")  # 28.6139 / 77.2090: coordinate-like


# ---------------------------------------------------------------------------
# Pseudonyms
# ---------------------------------------------------------------------------


@dataclass
class PseudonymMap:
    label_to_id: dict[str, uuid.UUID] = field(default_factory=dict)
    # Real values that must never appear in LLM-bound content (kept in memory only).
    names: list[str] = field(default_factory=list)
    secrets: list[str] = field(default_factory=list)  # ids, emails, coordinates as text
    _name_to_label: dict[str, str] = field(default_factory=dict)

    def label(self, member_id: uuid.UUID) -> str | None:
        return next((label for label, mid in self.label_to_id.items() if mid == member_id), None)

    def member_id(self, label: str) -> uuid.UUID | None:
        return self.label_to_id.get(label)

    def scrub(self, text: str, max_length: int = MAX_FREE_TEXT_LENGTH) -> str:
        """Replace every known name with its label; remove emails, phones and ids."""
        out = _EMAIL_RE.sub("[email removed]", text)  # before names: "priya@..." is one email
        out = _UUID_RE.sub("[id removed]", out)
        for m in reversed(_phone_matches(out)):
            out = out[: m.start()] + "[number removed]" + out[m.end():]
        for name in sorted(self._name_to_label, key=len, reverse=True):
            out = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", self._name_to_label[name], out, flags=re.IGNORECASE)
        return out[:max_length]


# Phase 1 relations -> labels. "other" (or no relation) gets "Member N".
RELATION_LABELS: dict[str, str] = {
    "self": "Account holder", "father": "Father", "mother": "Mother", "spouse": "Spouse", "son": "Son",
    "daughter": "Daughter", "brother": "Brother", "sister": "Sister", "grandfather": "Grandfather",
    "grandmother": "Grandmother",
}


def _relation_label(member: Any, index: int, used: set[str]) -> str:
    relation = getattr(member, "relation", None)
    key = relation.strip().lower() if isinstance(relation, str) else ""
    if key in RELATION_LABELS:
        base = RELATION_LABELS[key]
    elif key and key != "other":
        base = relation.strip().title()[:30]
    else:
        base = f"Member {index}"
    label, n = base, 2
    while label in used:
        label, n = f"{base} {n}", n + 1
    used.add(label)
    return label


def build_pseudonyms(
    members: Sequence[Any],
    *,
    other_names: Iterable[str] = (),
    other_secrets: Iterable[Any] = (),
) -> PseudonymMap:
    """Labels in the given order. `members` need .id and .name (ORM FamilyMember works).

    other_names: e.g. the account holder's name (replaced by "the account holder").
    other_secrets: e.g. the user id, email and home coordinates.
    """
    pmap = PseudonymMap()
    used: set[str] = set()
    for i, member in enumerate(members, start=1):
        label = _relation_label(member, i, used)
        pmap.label_to_id[label] = member.id
        pmap.secrets.append(str(member.id))
        name = (getattr(member, "name", None) or "").strip()
        if name:
            pmap.names.append(name)
            pmap._name_to_label.setdefault(name, label)
            for part in name.split():  # "Priya Sharma" -> also "Priya" and "Sharma"
                if len(part) >= 3:
                    pmap.names.append(part)
                    pmap._name_to_label.setdefault(part, label)
    for name in other_names:
        name = (name or "").strip()
        if name and name not in pmap._name_to_label:
            pmap.names.append(name)
            pmap._name_to_label[name] = "the account holder"
            for part in name.split():
                if len(part) >= 3 and part not in pmap._name_to_label:
                    pmap.names.append(part)
                    pmap._name_to_label[part] = "the account holder"
    for value in other_secrets:
        if value is None:
            continue
        pmap.secrets.append(str(value))
    return pmap


# ---------------------------------------------------------------------------
# Context models (exactly what is serialised into prompts)
# ---------------------------------------------------------------------------


class _Ctx(BaseModel):
    model_config = {"frozen": True}


class RoutineContext(_Ctx):
    activity: str
    local_time: str  # "HH:MM", user's local time
    days: list[str]
    status: str | None = None  # ok | unsafe | no_forecast (risk engine)
    level: str | None = None


AgeGroup = Literal["young child", "child", "adult", "older adult", "unknown"]


class MemberContext(_Ctx):
    label: str
    age: int | None
    age_group: AgeGroup
    conditions: list[str]  # approved condition codes only
    sensitivity: float
    level: str | None  # from the risk engine; the LLM must not change it
    score: int | None
    top_factors: list[str]
    contributions_pct: dict[str, float]
    missing_factors: list[str]
    routines: list[RoutineContext] = Field(default_factory=list)


class TravellerContext(_Ctx):
    label: str
    age: int | None
    conditions: list[str]
    level: str | None
    score: int | None
    top_factors: list[str]
    worst_stop_position: int | None


class TripStopContext(_Ctx):
    position: int
    place: str
    arrive_date: date
    leave_date: date
    nights: int
    elevation_m: float | None
    level: str | None
    score: int | None
    key_risks: list[str]
    air_quality: str  # status
    max_aqi: float | None
    min_c: float | None
    max_c: float | None
    max_uv: float | None
    temperatures_are_estimate: bool


class TripContext(_Ctx):
    trip_type: str
    start_date: date
    end_date: date
    travellers: list[TravellerContext]
    stops: list[TripStopContext]
    altitude_risk: str
    max_sleeping_elevation_m: float | None
    altitude_flags: list[str]
    warnings: list[str]
    acclimatisation_notes: list[str]
    checklist: list[str]
    plan_version: str


class LLMContext(_Ctx):
    context: Literal["home", "travel"]
    area: str | None  # city/area name only
    generated_at: datetime
    engine_version: str
    members: list[MemberContext] = Field(default_factory=list)
    environment: dict[str, float | str | None] = Field(default_factory=dict)
    data_quality: dict[str, str] = Field(default_factory=dict)  # provider -> live | cache | stale
    trip: TripContext | None = None

    def to_prompt_json(self) -> str:
        return json.dumps(self.model_dump(mode="json", exclude_none=True), ensure_ascii=False, separators=(",", ":"))


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------


def _phone_matches(text: str) -> list[re.Match[str]]:
    """Digit runs that look like phone numbers (10+ digits; ISO dates excluded)."""
    return [
        m for m in _PHONE_CANDIDATE_RE.finditer(text)
        if sum(c.isdigit() for c in m.group(0)) >= MIN_PHONE_DIGITS and not _ISO_DATE_RE.search(m.group(0))
    ]


def _round(value: Any) -> Any:
    return round(value, FLOAT_DECIMALS) if isinstance(value, float) else value


def age_group(age: int | None) -> AgeGroup:
    if age is None:
        return "unknown"
    if age < 5:
        return "young child"
    if age < 12:
        return "child"
    if age < 65:
        return "adult"
    return "older adult"


def _conditions(codes: Iterable[str]) -> list[str]:
    return sorted({c for c in codes if c in APPROVED_CONDITIONS})


def _hhmm(value: time) -> str:
    return value.strftime("%H:%M")


def _routines(member: Any, checks: Sequence[RoutineCheck], pmap: PseudonymMap) -> list[RoutineContext]:
    if checks:
        return [
            RoutineContext(
                activity=pmap.scrub(c.activity, MAX_ACTIVITY_LENGTH), local_time=_hhmm(c.start_time), days=list(c.days_of_week),
                status=c.status, level=c.level,
            )
            for c in checks
        ]
    return [
        RoutineContext(activity=pmap.scrub(r.activity, MAX_ACTIVITY_LENGTH), local_time=_hhmm(r.start_time), days=list(r.days_of_week))
        for r in (getattr(member, "routines", None) or [])
    ]


def environment_values(assessment: RiskAssessment) -> dict[str, float | str | None]:
    return {k: _round(assessment.inputs[k]) for k in ENVIRONMENT_KEYS if k in assessment.inputs}


def member_context(
    member: Any, label: str, assessment: RiskAssessment | None, pmap: PseudonymMap,
    routine_checks: Sequence[RoutineCheck] = (),
) -> MemberContext:
    return MemberContext(
        label=label,
        age=member.age,
        age_group=age_group(member.age),
        conditions=_conditions(member.conditions or []),
        sensitivity=_round(float(member.sensitivity)),
        level=assessment.level if assessment else None,
        score=assessment.score if assessment else None,
        top_factors=list(assessment.top_factors) if assessment else [],
        contributions_pct={k: _round(float(v)) for k, v in assessment.contributions.items()} if assessment else {},
        missing_factors=[m.factor for m in assessment.missing_factors] if assessment else [],
        routines=_routines(member, routine_checks, pmap),
    )


def build_family_context(
    members: Sequence[Any],
    assessments: Mapping[uuid.UUID, RiskAssessment],
    *,
    generated_at: datetime,
    area_name: str | None = None,
    routine_checks: Mapping[uuid.UUID, Sequence[RoutineCheck]] | None = None,
    account_name: str | None = None,
    secrets: Iterable[Any] = (),
) -> tuple[LLMContext, PseudonymMap]:
    """Home Mode context. `secrets`: user id, email, home lat/lon... (checked, never sent)."""
    pmap = build_pseudonyms(members, other_names=[account_name] if account_name else [], other_secrets=secrets)
    routine_checks = routine_checks or {}
    member_ctx = [
        member_context(m, pmap.label(m.id) or "", assessments.get(m.id), pmap, routine_checks.get(m.id, ()))
        for m in members
    ]
    first = next((assessments[m.id] for m in members if m.id in assessments), None)
    context = LLMContext(
        context="home",
        area=pmap.scrub(area_name, MAX_AREA_LENGTH) if area_name else None,
        generated_at=generated_at,
        engine_version=first.engine_version if first else "",
        members=member_ctx,
        environment=environment_values(first) if first else {},
        data_quality={k: v.source for k, v in first.data_sources.items()} if first else {},
    )
    assert_no_personal_data(context.to_prompt_json(), pmap)
    return context, pmap


def build_trip_context(
    plan: Any,
    members: Sequence[Any],
    *,
    trip_type: str,
    account_name: str | None = None,
    secrets: Iterable[Any] = (),
) -> tuple[LLMContext, PseudonymMap]:
    """Travel Mode context from a TripPlan (app.schemas.trip_plan) and the trip's members.

    Hospitals, stop coordinates and the trip name are left out on purpose.
    """
    pmap = build_pseudonyms(members, other_names=[account_name] if account_name else [], other_secrets=secrets)
    by_id = {m.id: m for m in members}
    travellers = [
        TravellerContext(
            label=pmap.label(t.member_id) or "Traveller",
            age=by_id[t.member_id].age if t.member_id in by_id else None,
            conditions=_conditions(by_id[t.member_id].conditions or []) if t.member_id in by_id else [],
            level=t.level, score=t.score, top_factors=list(t.top_factors), worst_stop_position=t.worst_stop_position,
        )
        for t in plan.travellers
    ]
    stops = [
        TripStopContext(
            position=s.position, place=pmap.scrub(s.place, MAX_AREA_LENGTH), arrive_date=s.arrive_date,
            leave_date=s.leave_date, nights=s.nights, elevation_m=_round(s.elevation_m), level=s.level, score=s.score,
            key_risks=[pmap.scrub(k) for k in s.key_risks], air_quality=s.air_quality.status,
            max_aqi=_round(s.air_quality.max_aqi), min_c=_round(s.weather.min_c), max_c=_round(s.weather.max_c),
            max_uv=_round(s.weather.max_uv), temperatures_are_estimate=s.weather.estimate,
        )
        for s in plan.stops
    ]
    dates = [s.arrive_date for s in plan.stops] + [s.leave_date for s in plan.stops]
    trip = TripContext(
        trip_type=trip_type,
        start_date=min(dates) if dates else plan.generated_at.date(),
        end_date=max(dates) if dates else plan.generated_at.date(),
        travellers=travellers,
        stops=stops,
        altitude_risk=plan.altitude.risk_category,
        max_sleeping_elevation_m=_round(plan.altitude.max_sleeping_elevation_m),
        altitude_flags=[pmap.scrub(f.message) for f in plan.altitude.flags],
        warnings=[pmap.scrub(w.message) for w in plan.warning_details],
        acclimatisation_notes=[pmap.scrub(n) for n in plan.acclimatisation_notes],
        checklist=[pmap.scrub(c.item, 100) for c in plan.checklist_details],
        plan_version=plan.plan_version,
    )
    context = LLMContext(
        context="travel", area=None, generated_at=plan.generated_at, engine_version=plan.engine_version, trip=trip
    )
    assert_no_personal_data(context.to_prompt_json(), pmap)
    return context, pmap


# ---------------------------------------------------------------------------
# The last line of defence: run on every string before it goes to an LLM / tracer
# ---------------------------------------------------------------------------


def find_personal_data(text: str, pmap: PseudonymMap) -> list[str]:
    """Kinds of personal data found in `text` (never the values themselves)."""
    found: list[str] = []
    for name in pmap.names:
        if len(name) >= 2 and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, flags=re.IGNORECASE):
            found.append("member or account name")
            break
    if any(s and re.search(rf"(?<![\w.]){re.escape(s)}(?![\w.])", text, flags=re.IGNORECASE) for s in pmap.secrets):
        found.append("id, email or coordinate")
    if _UUID_RE.search(text):
        found.append("uuid")
    if _EMAIL_RE.search(text):
        found.append("email address")
    if _phone_matches(text):
        found.append("phone number")
    if _PRECISE_NUMBER_RE.search(text):
        found.append("precise coordinate-like number")
    return found


def assert_no_personal_data(text: str, pmap: PseudonymMap) -> None:
    found = find_personal_data(text, pmap)
    if found:
        raise PrivacyViolation(f"personal data in LLM-bound content: {', '.join(found)}")
