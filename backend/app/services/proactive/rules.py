"""Phase 4 alert rules: pure, deterministic functions (no I/O, no clock, no LLM).

Input: one household (members, routines) + one environment snapshot + the time now.
Output: alert candidates with a dedupe key per rule + member + local day part. The job
(job.py) applies the daily cap, stores them through alerts.create_alert() and pushes.

Rules (docs/api-contract-phase4.md):
- air_bad    AQI enters Poor or worse in the next 3 h, or a member reaches High+ (air) in the next 3 h
- air_good   AQI drops to Satisfactory or better after a bad period ("good time for a walk until 11 AM")
- heat/cold  heat metric >= 39 °C or temperature <= 4 °C in the next 12 h (risk_config thresholds)
- level_rise a member's level rises by >= 2 steps vs the morning (08:00 local)
- routine    a routine starts within 2 h at High+ risk -> best alternative window (find_safe_hours)
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.ai.graph.state import MemberInput
from app.ai.tools.safe_hours import find_safe_hours
from app.services.alert_text import PersonRisk, level_breakdown
from app.services.environment.models import EnvironmentSnapshot
from app.services.proactive import config as cfg
from app.services.risk import HourlyRisk, MemberProfile, RoutineInput, check_routines, hourly_assessment
from app.services.risk import factors as fx
from app.services.risk.risk_config import LEVEL_ORDER

ONE_HOUR = timedelta(hours=1)
FACTOR_WORDS = {"air_quality": "air quality", "heat": "heat", "cold": "cold", "uv": "UV",
                "temperature_swing": "temperature swing", "altitude": "altitude"}


@dataclass(frozen=True)
class HouseholdMember:
    id: object  # uuid.UUID
    name: str
    profile: MemberProfile
    routines: list[RoutineInput] = field(default_factory=list)

    def as_input(self) -> MemberInput:
        return MemberInput(id=self.id, name=None, age=self.profile.age, conditions=list(self.profile.conditions),
                           sensitivity=self.profile.sensitivity, routines=list(self.routines))


@dataclass
class AlertCandidate:
    rule: str  # air_bad | air_good | heat | cold | level_rise | routine
    type: str  # air | weather | family | routine
    level: str
    title: str
    body: str
    member_ids: list = field(default_factory=list)
    dedupe_key: str = ""
    action_url: str | None = None
    topic: str = "air"  # for the optional AI sentence: air | heat | cold


# ---- helpers ----


def hour_floor(dt: datetime) -> datetime:
    return dt.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def clock(dt: datetime, tz: ZoneInfo) -> str:
    """'7 AM', '11:30 PM' (local)."""
    local = dt.astimezone(tz)
    hour = local.hour % 12 or 12
    suffix = "AM" if local.hour < 12 else "PM"
    return f"{hour}:{local.minute:02d} {suffix}" if local.minute else f"{hour} {suffix}"


def worst(levels: list[str]) -> str:
    return max(levels, key=fx.level_index) if levels else "Low"


def who_at_which_level(entries: list[tuple[HouseholdMember, HourlyRisk]]) -> str:
    """'Very High risk for Nivaan (heart disease, heat) — High risk for Nisha' (each member at
    THEIR OWN worst level; reasons for the highest only). Deterministic, no LLM."""
    return level_breakdown([
        PersonRisk(name=m.name, level=h.level, conditions=list(m.profile.conditions), top_factors=list(h.top_factors))
        for m, h in entries
    ])


def aqi_series(snapshot: EnvironmentSnapshot, start: datetime, hours: int) -> list[tuple[datetime, float, str]]:
    """(hour, CPCB AQI, category) from the hourly PM forecast, hours [start, start + hours)."""
    if snapshot.air_quality is None:
        return []
    end = start + timedelta(hours=hours)
    out = []
    for p in snapshot.air_quality.hourly:
        if start <= p.time < end:
            aqi = fx.cpcb_aqi(p.pm2_5, p.pm10)
            if aqi is not None:
                out.append((p.time, round(aqi[0]), fx.aqi_category(aqi[0])))
    return out


def dedupe_key(rule: str, member_id: object | None, when: datetime, tz: ZoneInfo) -> str:
    local = when.astimezone(tz)
    return f"{cfg.DEDUPE_PREFIX}:{rule}:{member_id or 'all'}:{local.date().isoformat()}:{cfg.day_part(local.hour)}"


def _run(points: list, good) -> list:
    """The first contiguous run of points (by hour) that satisfy good()."""
    run: list = []
    for p in points:
        if good(p) and (not run or p[0] == run[-1][0] + ONE_HOUR):
            run.append(p)
        elif run:
            break
    return run


# ---- the household evaluation ----


@dataclass
class Household:
    members: list[HouseholdMember]
    timezone: str
    existing_keys: set[str] = field(default_factory=set)  # today's hourly dedupe keys already stored


def evaluate(home: Household, snapshot: EnvironmentSnapshot, now: datetime) -> list[AlertCandidate]:
    """All alert candidates for one household, most severe first (not yet capped or deduped)."""
    tz = ZoneInfo(home.timezone)
    now_hour = hour_floor(now)
    hourly = {m.id: hourly_assessment(m.profile, snapshot, hours=cfg.LOOKAHEAD_HOURS, start=now) for m in home.members}
    out: list[AlertCandidate] = []
    out += _air_rules(home, snapshot, now_hour, hourly, tz)
    out += _heat_cold(home, snapshot, now_hour, hourly, tz)
    out += _level_rise(home, snapshot, now, hourly, tz)
    out += _routines(home, snapshot, now, tz)
    out.sort(key=lambda c: -fx.level_index(c.level))
    return out


def _next(hourly: list[HourlyRisk], now_hour: datetime, hours: int) -> list[HourlyRisk]:
    return [h for h in hourly if h.time <= now_hour + timedelta(hours=hours)]


def _air_rules(home: Household, snapshot: EnvironmentSnapshot, now_hour: datetime,
               hourly: dict, tz: ZoneInfo) -> list[AlertCandidate]:
    out = []
    series = aqi_series(snapshot, now_hour, cfg.LOOKAHEAD_HOURS + 1)
    past = aqi_series(snapshot, now_hour - timedelta(hours=6), 6)
    today = now_hour.astimezone(tz).date().isoformat()
    alerted_bad_today = any(k.startswith(f"{cfg.DEDUPE_PREFIX}:air_bad:") and f":{today}:" in k
                            for k in home.existing_keys)
    current = series[0] if series and series[0][0] == now_hour else None
    bad_now = current is not None and current[1] > cfg.AQI_BAD_ABOVE

    # Air turns bad (AQI) or a member reaches High+ mainly because of the air, in the next 3 h.
    soon = [p for p in series if p[0] <= now_hour + timedelta(hours=cfg.AIR_BAD_WITHIN_HOURS)]
    bad_soon = [p for p in soon if p[1] > cfg.AQI_BAD_ABOVE]
    high: list[tuple[HouseholdMember, HourlyRisk]] = []
    for m in home.members:
        coming = [h for h in _next(hourly[m.id], now_hour, cfg.AIR_BAD_WITHIN_HOURS)
                  if fx.level_index(h.level) >= fx.level_index(cfg.HIGH_LEVEL) and h.top_factors[:1] == ["air_quality"]]
        if coming:
            high.append((m, max(coming, key=lambda h: h.score)))
    if (bad_soon and (not bad_now or not alerted_bad_today)) or (high and not alerted_bad_today):
        peak = max(bad_soon, key=lambda p: p[1]) if bad_soon else max(soon, key=lambda p: p[1], default=None)
        levels = [h.level for _, h in high]
        if peak is not None and peak[2] in cfg.AQI_ALERT_LEVEL:
            levels.append(cfg.AQI_ALERT_LEVEL[peak[2]])
        level = worst(levels) if levels else cfg.HIGH_LEVEL
        if bad_now:
            title = f"Air is {current[2]} now (AQI {current[1]})"
        elif bad_soon:
            title = f"Air turning {bad_soon[0][2]} around {clock(bad_soon[0][0], tz)}"
        else:
            title = f"Air quality risk rising to {level}"
        body = (f"Forecast AQI reaches {peak[1]} ({peak[2]}) around {clock(peak[0], tz)}. " if peak else "")
        if high:
            body += f"{who_at_which_level(high)}. "
        body += "Keep outdoor time short and keep windows closed until the air improves."
        out.append(AlertCandidate(
            "air_bad", "air", level, title, body, [m.id for m, _ in high],
            dedupe_key("air_bad", None, now_hour, tz), cfg.ACTION_URLS["air"], "air"))

    # Air good again after a bad period.
    had_bad = bad_now or alerted_bad_today or any(p[1] > cfg.AQI_BAD_ABOVE for p in past)
    run = _run(series, lambda p: p[1] <= cfg.AQI_GOOD_MAX) if had_bad else []
    if run:
        start, end = run[0][0], run[-1][0] + ONE_HOUR
        title = (f"Air is better: good time for a walk until {clock(end, tz)}" if start == now_hour
                 else f"Air improves from {clock(start, tz)}: good time for a walk until {clock(end, tz)}")
        body = (f"Forecast AQI is {max(p[1] for p in run)} or lower (Satisfactory or better) from "
                f"{clock(start, tz)} to {clock(end, tz)}. A good window for a walk or to air your home.")
        out.append(AlertCandidate("air_good", "air", "Low", title, body, [], dedupe_key("air_good", None, start, tz),
                                  cfg.ACTION_URLS["air"], "air"))
    return out


def _heat_cold(home: Household, snapshot: EnvironmentSnapshot, now_hour: datetime,
               hourly: dict, tz: ZoneInfo) -> list[AlertCandidate]:
    if snapshot.weather is None:
        return []
    end = now_hour + timedelta(hours=cfg.LOOKAHEAD_HOURS + 1)
    points = [p for p in snapshot.weather.hourly if now_hour <= p.time < end and p.temperature_c is not None]
    out = []
    hot = [(p.time, round(fx.heat_metric_c(p.temperature_c, p.relative_humidity_pct)[0])) for p in points]
    hot = [h for h in hot if h[1] >= cfg.HEAT_ALERT_METRIC_C]
    cold = [(p.time, round(p.temperature_c)) for p in points if p.temperature_c <= cfg.COLD_ALERT_TEMP_C]
    for rule, hours, peak_fn, factor in (("heat", hot, max, "heat"), ("cold", cold, min, "cold")):
        if not hours:
            continue
        times = {t for t, _ in hours}
        peak = peak_fn(hours, key=lambda h: h[1])
        affected, levels = [], []
        affected_peaks: list[tuple[HouseholdMember, HourlyRisk]] = []
        for m in home.members:
            at = [h for h in hourly[m.id] if h.time in times]
            if at:
                lv = worst([h.level for h in at])
                levels.append(lv)
                if fx.level_index(lv) >= fx.level_index(cfg.HIGH_LEVEL):
                    affected.append(m)
                    # their worst hour in the period: level and top factor for the text
                    affected_peaks.append((m, max(at, key=lambda h: (fx.level_index(h.level), h.score))))
        level = worst(levels) if levels else cfg.HIGH_LEVEL
        first, last = hours[0][0], hours[-1][0] + ONE_HOUR
        if rule == "heat":
            title = f"Heat alert: feels like {peak[1]}°C around {clock(peak[0], tz)}"
            body = (f"The heat index is {round(cfg.HEAT_ALERT_METRIC_C)}°C or more from {clock(first, tz)} to "
                    f"{clock(last, tz)} (up to {peak[1]}°C). ")
            tip = "Plan outdoor time for cooler hours and drink water often."
        else:
            title = f"Cold alert: down to {peak[1]}°C around {clock(peak[0], tz)}"
            body = (f"The temperature is {round(cfg.COLD_ALERT_TEMP_C)}°C or below from {clock(first, tz)} to "
                    f"{clock(last, tz)} (down to {peak[1]}°C). ")
            tip = "Dress in warm layers and keep early-morning outings short."
        if affected:
            body += f"{who_at_which_level(affected_peaks)}. "
        out.append(AlertCandidate(rule, "weather", level, title, body + tip, [m.id for m in affected],
                                  dedupe_key(rule, None, first, tz), cfg.ACTION_URLS["weather"], factor))
    return out


def morning_level(profile: MemberProfile, snapshot: EnvironmentSnapshot, now: datetime, tz: ZoneInfo) -> str | None:
    """The member's level at 08:00 local today (None before 08:00 or without data)."""
    local = now.astimezone(tz)
    morning = local.replace(hour=cfg.MORNING_REFERENCE_HOUR, minute=0, second=0, microsecond=0)
    if local < morning:
        return None
    points = hourly_assessment(profile, snapshot, hours=1, start=morning - ONE_HOUR)
    return points[0].level if points else None


def _level_rise(home: Household, snapshot: EnvironmentSnapshot, now: datetime,
                hourly: dict, tz: ZoneInfo) -> list[AlertCandidate]:
    out = []
    now_hour = hour_floor(now)
    for m in home.members:
        base = morning_level(m.profile, snapshot, now, tz)
        coming = _next(hourly[m.id], now_hour, cfg.AIR_BAD_WITHIN_HOURS)
        if base is None or not coming:
            continue
        peak = max(coming, key=lambda h: (fx.level_index(h.level), h.score))
        if fx.level_index(peak.level) - fx.level_index(base) < cfg.LEVEL_RISE_STEPS:
            continue
        factor = FACTOR_WORDS.get(peak.top_factors[0], peak.top_factors[0]) if peak.top_factors else "the weather"
        out.append(AlertCandidate(
            "level_rise", "family", peak.level, f"{m.name}'s risk rises to {peak.level}",
            f"{m.name}'s risk was {base} this morning and is forecast to reach {peak.level} around "
            f"{clock(peak.time, tz)}, mainly because of {factor}. Check today's outlook for better hours.",
            [m.id], dedupe_key("level_rise", m.id, now_hour, tz), cfg.ACTION_URLS["family"],
            "heat" if factor == "heat" else "cold" if factor == "cold" else "air"))
    return out


def _routines(home: Household, snapshot: EnvironmentSnapshot, now: datetime, tz: ZoneInfo) -> list[AlertCandidate]:
    out = []
    limit = now + timedelta(hours=cfg.ROUTINE_WITHIN_HOURS)
    for m in home.members:
        if not m.routines:
            continue
        for check in check_routines(m.profile, m.routines, snapshot, home.timezone, after=now):
            start = check.next_occurrence_utc
            if start is None or start > limit or check.level is None:
                continue
            if fx.level_index(check.level) < fx.level_index(cfg.HIGH_LEVEL):
                continue
            factor = FACTOR_WORDS.get(check.top_factors[0], "") if check.top_factors else ""
            body = f"Forecast risk at {clock(start, tz)} is {check.level}" + (f", mainly {factor}. " if factor else ". ")
            safe = find_safe_hours(m.as_input(), snapshot, home.timezone, start.astimezone(tz).date(), now)
            better = [b for b in safe["best"] if fx.level_index(b["level"]) < fx.level_index(check.level)]
            if better:
                b = better[0]
                body += f"Better time today: {b['start_local']}-{b['end_local']} ({b['level']} risk)."
            else:
                body += "No lower-risk time is left today: consider an indoor alternative."
            out.append(AlertCandidate(
                "routine", "routine", check.level,
                f"{m.name}'s {check.activity} at {clock(start, tz)}: {check.level} risk"[:120],
                body, [m.id], dedupe_key("routine", m.id, start, tz), cfg.ACTION_URLS["routine"],
                "heat" if factor == "heat" else "cold" if factor == "cold" else "air"))
    return out


__all__ = ["AlertCandidate", "Household", "HouseholdMember", "LEVEL_ORDER", "aqi_series", "clock", "evaluate"]
