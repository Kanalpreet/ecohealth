"""Trip Health Plan: gather cached environment per stop, then build the plan (no LLM).

gather_environment() is the only async/I-O part; build_plan() is a pure function of the
trip, the gathered environment and `now`, so the same inputs always give the same plan.
Scores come from the EXISTING risk engine in travel context (altitude included).
See docs/travel.md "Trip Health Plan".
"""

import asyncio
import logging
from collections.abc import Awaitable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from app.services.environment.models import EnvironmentSnapshot
from app.services.risk import ENGINE_VERSION, MemberProfile, RiskAssessment, assess
from app.services.risk import factors as fx
from app.services.travel import plan_config as cfg
from app.services.travel import season
from app.services.travel.advice import build_warnings
from app.services.travel.altitude import AltitudeAnalysis, analyse, stop_gains
from app.services.travel.checklist import build_checklist
from app.services.travel.legs import build_legs
from app.services.travel.hospitals import HOSPITALS_UNAVAILABLE, NO_HOSPITALS_FOUND, nearest
from app.services.travel.models import StopConditions, StopEnvironment, StopInput, TripInput
from app.schemas.trip_plan import (
    PlanLeg,
    PlanAirQuality,
    PlanAltitude,
    PlanAltitudeFlag,
    PlanChecklistItem,
    PlanDay,
    PlanFreshness,
    PlanHospital,
    PlanNight,
    PlanStop,
    PlanTraveller,
    PlanTravellerStop,
    PlanWarning,
    PlanWeather,
    TripPlan,
)

logger = logging.getLogger(__name__)

# Used only to read a stop's conditions when a trip has no travellers left.
_REFERENCE_PROFILE = MemberProfile(name=None, age=30)


class TravelEnvironment(Protocol):
    """CachedEnvironmentService (or a test fake)."""

    async def get_snapshot(self, latitude: float, longitude: float) -> EnvironmentSnapshot: ...
    async def get_climate_normals(self, latitude: float, longitude: float) -> Any: ...
    async def get_hospitals(self, latitude: float, longitude: float) -> Any: ...
    async def get_elevations(self, points: Sequence[tuple[float, float]]) -> list[float | None]: ...


# ---------------------------------------------------------------------------
# Gathering (I/O): never raises; every failure becomes a note
# ---------------------------------------------------------------------------


_BACKGROUND: set[asyncio.Task] = set()  # calls still running after the plan's time budget


def _finished(task: asyncio.Task) -> None:
    _BACKGROUND.discard(task)
    if not task.cancelled() and task.exception() is not None:  # retrieve it: no "never retrieved" noise
        logger.warning("Trip plan: background provider call failed (%s)", type(task.exception()).__name__)


async def _guarded(call: Awaitable[Any], what: str) -> Any:
    """Wait at most PROVIDER_TIMEOUT_SECONDS. A slow call is NOT cancelled: it keeps running
    (shielded) so its result still reaches the cache for the next plan."""
    task = asyncio.ensure_future(call)
    try:
        return await asyncio.wait_for(asyncio.shield(task), timeout=cfg.PROVIDER_TIMEOUT_SECONDS)
    except TimeoutError:
        logger.warning("Trip plan: %s is slow; continuing without it", what)
        _BACKGROUND.add(task)
        task.add_done_callback(_finished)
        return None
    except Exception as exc:  # noqa: BLE001 - one provider must never sink the plan
        logger.warning("Trip plan: %s failed (%s)", what, type(exc).__name__)
        return None


async def _stop_environment(
    env: TravelEnvironment, stop: StopInput, timezone: str, today: date, include_hospitals: bool
) -> StopEnvironment:
    result = StopEnvironment(elevation_m=stop.elevation_m)
    horizon = season.horizon_dates(today)

    async def weather() -> None:
        if any(d in horizon for d in stop.dates):
            result.snapshot = await _guarded(env.get_snapshot(stop.lat, stop.lon), "snapshot")
            if result.snapshot is None:
                result.notes.append(f"The forecast for {stop.place} is temporarily unavailable.")
        covered = season.forecast_dates(result.snapshot, timezone)
        if any(d not in covered for d in stop.dates):
            result.normals = await _guarded(env.get_climate_normals(stop.lat, stop.lon), "seasonal estimate")
            if result.normals is None or result.normals.value is None:
                result.notes.append(f"The seasonal estimate for {stop.place} is temporarily unavailable.")

    async def hospitals() -> None:
        if include_hospitals:
            result.hospitals = await _guarded(env.get_hospitals(stop.lat, stop.lon), "hospitals")

    await asyncio.gather(weather(), hospitals())
    if result.elevation_m is None and result.snapshot is not None:
        result.elevation_m = result.snapshot.elevation_m
    return result


async def gather_environment(
    env: TravelEnvironment | None, trip: TripInput, now: datetime, include_hospitals: bool = True
) -> dict[int, StopEnvironment]:
    """Environment per stop position. With no environment service, everything is empty."""
    if env is None:
        return {s.position: StopEnvironment(elevation_m=s.elevation_m) for s in trip.stops}
    today = now.astimezone(ZoneInfo(trip.timezone)).date()
    missing = [s for s in trip.stops if s.elevation_m is None]
    filled: dict[int, float | None] = {}
    if missing:
        values = await _guarded(env.get_elevations([(s.lat, s.lon) for s in missing]), "elevation")
        if values and len(values) == len(missing):
            filled = {s.position: v for s, v in zip(missing, values, strict=True)}
    stops = [replace(s, elevation_m=filled.get(s.position, s.elevation_m)) for s in trip.stops]
    results = await asyncio.gather(
        *(_stop_environment(env, s, trip.timezone, today, include_hospitals) for s in stops)
    )
    return {s.position: r for s, r in zip(stops, results, strict=True)}


# ---------------------------------------------------------------------------
# Building (pure)
# ---------------------------------------------------------------------------


@dataclass
class _DayResult:
    day: date
    assessment: RiskAssessment


def _worse(a: RiskAssessment | None, b: RiskAssessment) -> RiskAssessment:
    return b if a is None or b.score > a.score else a


def _level_basis(a: RiskAssessment | None) -> str:
    """Altitude alone at low elevation (sub-score 0) says nothing: no level is shown then,
    instead of a misleading "Low" (design.md §9: never invent a result)."""
    if a is None or not a.factors:
        return "no_data"
    present = {f.factor for f in a.factors}
    if present == {"altitude"}:
        return "altitude_only" if a.factors[0].sub_score > 0 else "no_data"
    return "partial" if a.missing_factors else "full"


def _has_level(a: RiskAssessment | None) -> bool:
    return _level_basis(a) != "no_data"


class _StopScorer:
    """Scores every day of one stop for one profile and collects the stop's conditions."""

    def __init__(self, stop: StopInput, env: StopEnvironment, trip: TripInput, now: datetime) -> None:
        self.stop, self.env, self.now, self.tz = stop, env, now, trip.timezone
        self.forecast = season.forecast_dates(env.snapshot, trip.timezone)
        self.normals = env.normals.value if env.normals is not None else None
        self.normals_source = env.normals.source if env.normals is not None else None
        self.snapshot = (
            env.snapshot.model_copy(update={"elevation_m": stop.elevation_m}) if env.snapshot is not None else None
        )
        self.weather_hours = (
            {p.time for p in env.snapshot.weather.hourly} if env.snapshot is not None and env.snapshot.weather else set()
        )
        self.temps: list[float] = []
        self.maxima: list[float] = []
        self.uv: list[float] = []
        self.aqi: list[float] = []
        self.estimate = False

    def basis(self, day: date) -> season.DataBasis:
        return season.day_basis(day, self.forecast, self.normals)

    def _collect(self, a: RiskAssessment, seasonal_max: bool = False) -> None:
        t = a.inputs.get("temperature_c")
        if isinstance(t, (int, float)):
            self.temps.append(float(t))
            if seasonal_max:
                self.maxima.append(float(t))
        if isinstance(a.inputs.get("uv_index"), (int, float)):
            self.uv.append(float(a.inputs["uv_index"]))
        if isinstance(a.inputs.get("aqi"), (int, float)):
            self.aqi.append(float(a.inputs["aqi"]))

    def score_day(self, profile: MemberProfile, day: date, collect: bool) -> RiskAssessment:
        basis = self.basis(day)
        worst: RiskAssessment | None = None
        if basis == "forecast":
            for hour in season.hours_of_day(day, self.tz):
                if hour not in self.weather_hours:
                    continue
                a = assess(profile, self.snapshot, at_time=hour, context="travel")
                if collect:
                    self._collect(a)
                    t = a.inputs.get("temperature_c")
                    if isinstance(t, (int, float)):
                        self.maxima.append(float(t))
                worst = _worse(worst, a)
        elif basis == "seasonal_estimate":
            climate = season.climate_day(self.normals, day)
            snap, times = season.seasonal_snapshot(
                climate, day, self.tz, self.stop.elevation_m, self.now, self.normals_source
            )
            for t in times:
                a = assess(profile, snap, at_time=t, context="travel")
                if collect:
                    self.estimate = True
                    self._collect(a, seasonal_max=(t == max(times) and climate.max_c is not None))
                worst = _worse(worst, a)
        if worst is None:  # unavailable: altitude only (or nothing)
            snap = EnvironmentSnapshot(latitude=0.0, longitude=0.0, generated_at=self.now, elevation_m=self.stop.elevation_m)
            worst = assess(profile, snap, at_time=self.now, context="travel")
        return worst

    def conditions(self, sleeps_here: bool) -> StopConditions:
        return StopConditions(
            position=self.stop.position,
            place=self.stop.place,
            elevation_m=self.stop.elevation_m,
            sleeps_here=sleeps_here,
            max_c=max(self.maxima) if self.maxima else None,
            min_c=min(self.temps) if self.temps else None,
            max_uv=max(self.uv) if self.uv else None,
            max_aqi=max(self.aqi) if self.aqi else None,
            estimate=self.estimate,
            mosquito_region=season.mosquito_season(self.stop.lat, self.stop.lon, self.stop.elevation_m, self.stop.dates),
        )


def _air_quality(stop: StopInput, env: StopEnvironment, today: date, tz: str, max_aqi: float | None) -> tuple[PlanAirQuality, dict[date, str]]:
    covered = season.air_dates(env.snapshot, tz)
    horizon = season.horizon_dates(today)
    per_day = {
        d: ("forecast" if d in covered else "unavailable" if d in horizon else "not_available_yet") for d in stop.dates
    }
    statuses = set(per_day.values())
    if "forecast" in statuses:
        status = "forecast"
        note = cfg.AIR_NOT_AVAILABLE_YET if "not_available_yet" in statuses else None
    elif "unavailable" in statuses:
        status, note = "unavailable", cfg.AIR_UNAVAILABLE
    else:
        status, note = "not_available_yet", cfg.AIR_NOT_AVAILABLE_YET
    category = fx.aqi_category(max_aqi) if max_aqi is not None else None
    return PlanAirQuality(status=status, max_aqi=max_aqi, category=category, note=note), per_day


def _key_risks(assessments: list[RiskAssessment]) -> list[str]:
    ranked: list[tuple[float, str]] = []
    for a in assessments:
        for f in a.top_factors:
            ranked.append((a.contributions.get(f, 0.0) * a.score, f))
    ordered = [f for _, f in sorted(ranked, key=lambda x: -x[0])]
    return [cfg.FACTOR_LABELS[f] for f in dict.fromkeys(ordered)][: cfg.KEY_RISKS_MAX]


def _altitude_schema(analysis: AltitudeAnalysis) -> PlanAltitude:
    return PlanAltitude(
        risk_category=analysis.risk_category,
        max_elevation_m=analysis.max_elevation_m,
        max_sleeping_elevation_m=analysis.max_sleeping_elevation_m,
        baseline_elevation_m=analysis.baseline_elevation_m,
        nights=[PlanNight(**n.__dict__) for n in analysis.nights],
        flags=[PlanAltitudeFlag(**f.__dict__) for f in analysis.flags],
    )


def build_plan(trip: TripInput, envs: dict[int, StopEnvironment], now: datetime) -> TripPlan:
    tz = trip.timezone
    today = now.astimezone(ZoneInfo(tz)).date()
    stops = [
        replace(s, elevation_m=s.elevation_m if s.elevation_m is not None else envs.get(s.position, StopEnvironment()).elevation_m)
        for s in trip.stops
    ]
    analysis = analyse(stops, trip.start_date, trip.end_date)
    gains = stop_gains(stops)
    nights_per_stop: dict[int, int] = {}
    for night in analysis.nights:
        nights_per_stop[night.stop_position] = nights_per_stop.get(night.stop_position, 0) + 1

    profiles = [(t.member_id, t.profile) for t in trip.travellers] or [(None, _REFERENCE_PROFILE)]
    per_traveller: dict[Any, list[tuple[StopInput, RiskAssessment, date]]] = {mid: [] for mid, _ in profiles}
    plan_stops: list[PlanStop] = []
    conditions: list[StopConditions] = []
    freshness: list[PlanFreshness] = []
    hospitals: list[PlanHospital] = []
    hospital_notes: list[str] = []
    hospital_lookup_failed = False
    bases: list[str] = []

    for stop in stops:
        env = envs.get(stop.position, StopEnvironment())
        scorer = _StopScorer(stop, env, trip, now)
        worst_here: list[RiskAssessment] = []
        for index, (member_id, profile) in enumerate(profiles):
            days = [_DayResult(d, scorer.score_day(profile, d, collect=index == 0)) for d in stop.dates]
            worst = max(days, key=lambda r: (r.assessment.score, -r.day.toordinal()))
            per_traveller[member_id].append((stop, worst.assessment, worst.day))
            worst_here.append(worst.assessment)
        stop_conditions = scorer.conditions(sleeps_here=nights_per_stop.get(stop.position, 0) > 0)
        conditions.append(stop_conditions)

        air, air_days = _air_quality(stop, env, today, tz, stop_conditions.max_aqi)
        day_bases = {d: scorer.basis(d) for d in stop.dates}
        basis = season.stop_basis(day_bases.values())
        bases.append(basis)
        top = max(worst_here, key=lambda a: a.score) if trip.travellers else None
        scored = _has_level(top)
        missing = sorted({m.factor for a in worst_here for m in a.missing_factors})
        notes = list(env.notes)
        if stop_conditions.estimate:
            notes.append("Temperatures for some days are a seasonal estimate (average of past years).")
        plan_stops.append(PlanStop(
            position=stop.position,
            place=stop.place,
            arrive_date=stop.arrive_date,
            leave_date=stop.leave_date,
            elevation_m=stop.elevation_m,
            altitude_gain_m=gains[stop.position],
            nights=nights_per_stop.get(stop.position, 0),
            level=top.level if scored else None,
            score=top.score if scored else None,
            key_risks=_key_risks(worst_here) if trip.travellers else [],
            data_basis=basis,
            days=[PlanDay(date=d, data_basis=day_bases[d], air_quality=air_days[d]) for d in stop.dates],
            air_quality=air,
            weather=PlanWeather(
                min_c=stop_conditions.min_c, max_c=stop_conditions.max_c, max_uv=stop_conditions.max_uv,
                estimate=stop_conditions.estimate,
            ),
            missing_factors=missing,
            notes=notes,
        ))

        if env.snapshot is not None:
            freshness.extend(
                PlanFreshness(stop_position=stop.position, provider=p, source=s.source, fetched_at=s.fetched_at)
                for p, s in env.snapshot.sources.items()
            )
        for cached, name in ((env.normals, "open-meteo-historical"), (env.hospitals, "openstreetmap-overpass")):
            if cached is not None and cached.source is not None:
                freshness.append(PlanFreshness(
                    stop_position=stop.position, provider=name, source=cached.source.source,
                    fetched_at=cached.source.fetched_at,
                ))

        if env.hospitals is not None and env.hospitals.value is not None:
            found = nearest(env.hospitals.value, stop.lat, stop.lon)
            if not found:
                hospital_notes.append(NO_HOSPITALS_FOUND.format(place=stop.place))
            hospitals.extend(
                PlanHospital(**h.__dict__, stop_position=stop.position, place=stop.place) for h in found
            )
        else:
            hospital_notes.append(HOSPITALS_UNAVAILABLE.format(place=stop.place))
            hospital_lookup_failed = True

    travellers = []
    for traveller in trip.travellers:
        entries = per_traveller[traveller.member_id]
        stop_items = [
            PlanTravellerStop(
                position=s.position, place=s.place,
                level=a.level if _has_level(a) else None, score=a.score if _has_level(a) else None,
                top_factors=a.top_factors, worst_date=d, level_basis=_level_basis(a),
            )
            for s, a, d in entries
        ]
        worst_stop, worst_a, _ = max(entries, key=lambda e: (e[1].score, -e[0].position)) if entries else (None, None, None)
        has = _has_level(worst_a)
        travellers.append(PlanTraveller(
            member_id=traveller.member_id,
            name=traveller.profile.name,
            level=worst_a.level if has else None,
            score=worst_a.score if has else None,
            top_factors=worst_a.top_factors if has else [],
            worst_stop_position=worst_stop.position if has else None,
            level_basis=_level_basis(worst_a),
            stops=stop_items,
        ))

    warnings = build_warnings(trip.travellers, conditions, analysis.high_altitude)
    months = {d.month for s in stops for d in s.dates}
    checklist = build_checklist(trip.trip_type, trip.travellers, conditions, analysis.high_altitude, months)

    trip_basis = season.stop_basis(bases)  # type: ignore[arg-type]
    notes: list[str] = []
    if trip_basis == "unavailable":
        notes.append(cfg.ALL_DATA_UNAVAILABLE)
    if "seasonal_estimate" in bases:
        notes.append(cfg.SEASONAL_NOTE)
    if any(s.air_quality.status != "forecast" for s in plan_stops):
        notes.append(cfg.AIR_NOT_AVAILABLE_YET if any(s.air_quality.status == "not_available_yet" for s in plan_stops)
                     else cfg.AIR_UNAVAILABLE)
    if trip.travellers == []:
        notes.append("This trip has no travellers, so no personal risk levels are shown.")

    unique_hospitals: dict[str, PlanHospital] = {}
    for h in hospitals:
        unique_hospitals.setdefault(h.name, h)  # the frontend lists hospitals by name

    return TripPlan(
        trip_id=trip.trip_id,
        generated_at=now,
        disclaimer=cfg.DISCLAIMER,
        travellers=travellers,
        stops=plan_stops,
        acclimatisation_notes=analysis.notes,
        packing_checklist=[i.item for i in checklist],
        warnings=list(dict.fromkeys(w.message for w in warnings)),
        hospitals=list(unique_hospitals.values()),
        plan_version=cfg.PLAN_VERSION,
        engine_version=ENGINE_VERSION,
        data_basis=trip_basis,
        notes=list(dict.fromkeys(notes)),
        altitude=_altitude_schema(analysis),
        warning_details=[PlanWarning(**w.__dict__) for w in warnings],
        checklist_details=[PlanChecklistItem(**i.__dict__) for i in checklist],
        hospital_notes=hospital_notes,
        hospital_lookup_failed=hospital_lookup_failed,
        data_freshness=freshness,
        attributions=list(cfg.ATTRIBUTIONS),
        legs=[PlanLeg(**leg.__dict__) for leg in build_legs(conditions)],
    )


async def make_plan(env: TravelEnvironment | None, trip: TripInput, now: datetime, include_hospitals: bool = True) -> TripPlan:
    envs = await gather_environment(env, trip, now, include_hospitals=include_hospitals)
    return build_plan(trip, envs, now)
