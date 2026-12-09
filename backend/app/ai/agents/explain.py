"""Best time to go out and the explanation of an advice (Phase 2). Deterministic code only.

Built from what the tools and the risk engine really returned: measurements with their
provider and time, each member's factors, evidence per claim, sources, data freshness
and the uncertainties. Claims use LABELS here; the caller maps labels to the owner's
member names (with_names) after the run, like the advice text.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from app.ai import fallback_config as fcfg
from app.ai.context import age_group, environment_values
from app.ai.schemas import (
    BestTime,
    Evidence,
    Explanation,
    ExplanationSource,
    FactorItem,
    FamilyAdvice,
    Freshness,
    Measurement,
    MemberFactors,
    TripAdvice,
)
from app.ai.tools.context import ToolContext
from app.ai.tools.safe_hours import find_safe_hours
from app.services.risk import MemberProfile, RiskAssessment, assess
from app.services.risk.conditions_config import label_for
from app.services.risk.risk_config import ENGINE_VERSION

# metric key -> (display name, unit, provider)
METRICS: dict[str, tuple[str, str, str]] = {
    "aqi": ("AQI (CPCB)", "AQI", "open-meteo-air-quality"),
    "pm2_5": ("PM2.5", "µg/m³", "open-meteo-air-quality"),
    "pm10": ("PM10", "µg/m³", "open-meteo-air-quality"),
    "temperature_c": ("Temperature", "°C", "open-meteo-weather"),
    "heat_metric_c": ("Feels like (heat index)", "°C", "open-meteo-weather"),
    "relative_humidity_pct": ("Humidity", "%", "open-meteo-weather"),
    "uv_index": ("UV index", "UV", "open-meteo-weather"),
    "temperature_swing_c": ("Day-night temperature swing", "°C", "open-meteo-weather"),
}
FACTOR_UNITS = {"air_quality": "AQI", "heat": "°C", "cold": "°C", "temperature_swing": "°C", "uv": "UV",
                "altitude": "m"}
DATA_SOURCES = {
    "open-meteo": ExplanationSource(id="open-meteo", kind="data", title="Open-Meteo weather, air quality and elevation APIs",
                                    publisher="Open-Meteo.com (CAMS, Copernicus DEM)", url="https://open-meteo.com"),
    "risk-engine": ExplanationSource(id="risk-engine", kind="data", title=f"EcoHealth risk engine {ENGINE_VERSION}",
                                     publisher="EcoHealth (deterministic, see docs/risk-engine.md)"),
}
STALE_NOTE = {"open-meteo-weather": "Weather", "open-meteo-air-quality": "Air-quality",
              "open-meteo-elevation": "Elevation"}


def _provider_group(provider: str) -> str:
    return "open-meteo" if provider.startswith("open-meteo") else provider


def fill_safe_hours(ctx: ToolContext) -> None:
    """Members the Activity Planner did not cover still get their best time (same tool code)."""
    snap = ctx.snapshots.get("home")
    if ctx.kind != "daily" or snap is None:
        return
    today = ctx.now.astimezone(ZoneInfo(ctx.timezone)).date()
    for label, member in ctx.members.items():
        if label not in ctx.safe_hours:
            ctx.safe_hours[label] = find_safe_hours(member, snap, ctx.timezone, today, ctx.now,
                                                    scrub=lambda s: ctx.pmap.scrub(s, 80))


def best_times(ctx: ToolContext, label: str) -> list[BestTime]:
    found = ctx.safe_hours.get(label) or {}
    return [BestTime(start=datetime.fromisoformat(w["start"].replace("Z", "+00:00")),
                     end=datetime.fromisoformat(w["end"].replace("Z", "+00:00")), reason=w["reason"])
            for w in found.get("best", [])]


def _source_ids_for(card_sources: list, extra: list[str]) -> list[str]:
    by_title = {ref.title: sid for sid, ref in fcfg.SOURCES.items()}
    ids = [by_title[s.title] for s in card_sources if s.title in by_title]
    return list(dict.fromkeys([*ids, *extra]))


def build_explanation(
    ctx: ToolContext, advice: FamilyAdvice | TripAdvice, assessments: dict, *, missing_data: list[str],
    fallback_note: str | None,
) -> Explanation:
    ex = Explanation()
    label_of = {m.id: label for label, m in ctx.members.items()}
    # ---- measurements and freshness ----
    if ctx.kind == "daily" and "home" in ctx.snapshots:
        snap = ctx.snapshots["home"]
        values = environment_values(assess(MemberProfile(), snap))
        for key, (name, unit, provider) in METRICS.items():
            v = values.get(key)
            if isinstance(v, int | float):
                src = snap.sources.get(provider)
                ex.measurements.append(Measurement(metric=name, value=round(float(v), 1), unit=unit, source=provider,
                                                   as_of=src.fetched_at if src else snap.generated_at))
        ex.data_freshness = [Freshness(provider=p, source=s.source, fetched_at=s.fetched_at) for p, s in snap.sources.items()]
        for p, s in snap.sources.items():
            if s.source == "stale":
                ex.uncertainty.append(f"{STALE_NOTE.get(p, p)} data is an older copy (fetched {s.fetched_at:%Y-%m-%d %H:%M} UTC).")
        if values.get("aqi") is not None:
            ex.evidence.append(Evidence(claim=f"Current AQI is {round(values['aqi'])} ({values.get('aqi_category')}).",
                                        kind="measured", source_ids=["open-meteo"]))
        if values.get("temperature_c") is not None:
            ex.evidence.append(Evidence(claim=f"Current temperature is {round(values['temperature_c'])} °C.",
                                        kind="measured", source_ids=["open-meteo"]))
    elif ctx.plan is not None:
        plan = ctx.plan
        places = {s.position: ctx.pmap.scrub(s.place, 60) for s in plan.stops}
        for s in plan.stops:
            place = places[s.position]
            for name, value, unit, provider in (
                (f"Max AQI at {place}", s.air_quality.max_aqi, "AQI", "open-meteo-air-quality"),
                (f"Min temperature at {place}", s.weather.min_c, "°C", "open-meteo-weather"),
                (f"Max temperature at {place}", s.weather.max_c, "°C", "open-meteo-weather"),
                (f"Elevation of {place}", s.elevation_m, "m", "open-meteo-elevation"),
            ):
                if value is not None:
                    ex.measurements.append(Measurement(metric=name, value=round(float(value), 1), unit=unit,
                                                       source=provider, as_of=plan.generated_at))
            if s.weather.estimate:
                ex.uncertainty.append(f"Temperatures at {place} are partly seasonal estimates (beyond the forecast).")
        ex.data_freshness = [Freshness(provider=f.provider, source=f.source, fetched_at=f.fetched_at,
                                       place=places.get(f.stop_position)) for f in plan.data_freshness]
        if any(f.source == "stale" for f in plan.data_freshness):
            ex.uncertainty.append("Some trip data is an older cached copy.")
    # ---- member factors ----
    for card in advice.members:
        m = next((x for x in ctx.members.values() if x.id == card.member_id), None)
        profile = [label_for(c) for c in (m.conditions if m else []) if c != "none"]
        if m is not None and age_group(m.age) in ("older adult", "child", "young child"):
            profile.append(age_group(m.age))
        a: RiskAssessment | None = assessments.get(card.member_id)
        if a is not None:
            factors = [FactorItem(factor=f.factor, value=round(f.value, 1), unit=FACTOR_UNITS.get(f.factor),
                                  contribution_pct=round(f.contribution_pct, 1)) for f in a.factors]
            for miss in a.missing_factors:
                ex.uncertainty.append(f"{label_of.get(card.member_id, card.relation)}: {miss.factor.replace('_', ' ')} "
                                      f"was not scored ({miss.reason}).")
        else:
            factors = [FactorItem(factor=f, value=None, unit=FACTOR_UNITS.get(f), contribution_pct=None)
                       for f in card.top_factors]
        ex.member_factors.append(MemberFactors(member_id=card.member_id, profile=profile, factors=factors))
        if card.level:
            ex.evidence.append(Evidence(claim=f"{card.relation}'s risk level is {card.level} (score {card.score}).",
                                        kind="measured", source_ids=["risk-engine", "open-meteo"]))
        for bt in card.best_time:
            tz = ZoneInfo(ctx.timezone)
            ex.evidence.append(Evidence(
                claim=f"Best time to go out for {card.relation}: {bt.start.astimezone(tz):%H:%M}-{bt.end.astimezone(tz):%H:%M}.",
                kind="forecast", source_ids=["open-meteo", "risk-engine"]))
        ids = _source_ids_for(card.sources, [])
        for action in card.actions:
            ex.evidence.append(Evidence(claim=action, kind="guidance", source_ids=ids))
    # ---- sources ----
    cited = list(dict.fromkeys(sid for e in ex.evidence if e.kind == "guidance" for sid in e.source_ids))
    ex.sources = [ExplanationSource(id=sid, kind="health", **fcfg.SOURCES[sid].model_dump()) for sid in cited
                  if sid in fcfg.SOURCES]
    ex.sources += list(DATA_SOURCES.values())
    # ---- uncertainty ----
    if ctx.safe_hours:
        ex.uncertainty.append("Hourly air quality is a model forecast; hourly AQI values are indicative.")
    if any(p.review_status != "reviewed" for p in ctx.passages.values()) or advice.source == "template":
        ex.uncertainty.append("The health guidance texts are awaiting review by a medical professional.")
    ex.uncertainty += [f"Missing or limited data: {m}" for m in missing_data]
    if fallback_note:
        ex.uncertainty.append(fallback_note)
    ex.uncertainty = list(dict.fromkeys(ex.uncertainty))[:12]
    return ex
