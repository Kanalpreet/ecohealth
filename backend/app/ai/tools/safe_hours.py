"""find_safe_hours (Phase 2): the best and worst daytime hours for one member on one date.

Deterministic, no LLM. Each daytime hour is scored by the risk engine's
hourly_assessment(), which uses the hourly air-quality and temperature (heat/cold, UV)
forecast together with the member's own risk factors (age, conditions, sensitivity).
Then:
- windows = every run of WINDOW_HOURS consecutive daytime hours;
- best = up to 2 non-overlapping windows with the lowest (worst level, mean score);
- worst = the window with the highest (worst level, mean score);
- routines on that date are checked at their start hour (level >= High -> "unsafe").
Missing forecast hours are skipped and reported, never scored as 0.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.ai.graph.state import MemberInput
from app.services.environment.models import EnvironmentSnapshot
from app.services.risk import HourlyRisk, MemberProfile, hourly_assessment
from app.services.risk.factors import level_index
from app.services.risk.risk_config import DEFAULT_SAFE_BELOW

DAY_START_HOUR = 6  # first daytime hour (local)
DAY_END_HOUR = 21  # daytime hours start before 21:00 local
WINDOW_HOURS = 2
MAX_BEST = 2
FORECAST_HOURS = 48
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
FACTOR_WORDS = {"air_quality": "air quality", "heat": "heat", "cold": "cold", "uv": "UV",
                "temperature_swing": "temperature swing", "altitude": "altitude"}
ONE_HOUR = timedelta(hours=1)


def _profile(member: MemberInput) -> MemberProfile:
    return MemberProfile(age=member.age, conditions=member.conditions, sensitivity=member.sensitivity)


def _windows(hours: list[HourlyRisk]) -> list[list[HourlyRisk]]:
    size = min(WINDOW_HOURS, len(hours))
    out = []
    for i in range(len(hours) - size + 1):
        run = hours[i:i + size]
        if all(b.time - a.time == ONE_HOUR for a, b in zip(run, run[1:], strict=False)):
            out.append(run)
    return out


def _key(run: list[HourlyRisk]) -> tuple[int, float]:
    return max(level_index(h.level) for h in run), sum(h.score for h in run) / len(run)


def _factors(run: list[HourlyRisk]) -> list[str]:
    seen: list[str] = []
    for h in run:
        for f in h.top_factors[:1]:
            if f not in seen:
                seen.append(f)
    return [FACTOR_WORDS.get(f, f) for f in seen]


def _window(run: list[HourlyRisk], tz: ZoneInfo, kind: str) -> dict:
    worst = max((h.level for h in run), key=level_index)
    mean = round(sum(h.score for h in run) / len(run))
    factors = _factors(run)
    if kind == "best":
        reason = f"Lowest forecast risk in the daytime ({worst}, score {mean})"
    else:
        reason = f"Highest forecast risk in the daytime ({worst}, score {mean})"
    if factors:
        reason += f"; main factor: {', '.join(factors)}"
    start, end = run[0].time, run[-1].time + ONE_HOUR
    return {
        "start": start.isoformat().replace("+00:00", "Z"), "end": end.isoformat().replace("+00:00", "Z"),
        "start_local": start.astimezone(tz).strftime("%H:%M"), "end_local": end.astimezone(tz).strftime("%H:%M"),
        "level": worst, "score": mean, "reason": reason,
    }


def find_safe_hours(
    member: MemberInput, snapshot: EnvironmentSnapshot, timezone: str, day: date, now: datetime,
    scrub: Callable[[str], str] = lambda s: s,
) -> dict:
    tz = ZoneInfo(timezone)
    profile = _profile(member)
    hourly = hourly_assessment(profile, snapshot, hours=FORECAST_HOURS, start=now)
    by_time = {h.time: h for h in hourly}
    daytime = [
        h for h in hourly
        if h.time.astimezone(tz).date() == day and DAY_START_HOUR <= h.time.astimezone(tz).hour < DAY_END_HOUR
    ]
    result: dict = {"date": day.isoformat(), "hours_scored": len(daytime), "best": [], "worst": [], "routines": []}
    if daytime:
        windows = _windows(daytime)
        for run in sorted(windows, key=_key):
            if len(result["best"]) == MAX_BEST:
                break
            if all(run[0].time >= b[-1].time + ONE_HOUR or run[-1].time + ONE_HOUR <= b[0].time
                   for b in result.setdefault("_best_runs", [])):
                result["_best_runs"].append(run)
                result["best"].append(_window(run, tz, "best"))
        if windows:
            result["worst"].append(_window(max(windows, key=_key), tz, "worst"))
        result.pop("_best_runs", None)
        missing = sorted({f for h in daytime for f in h.missing_factors})
        if missing:
            result["missing_factors"] = missing
    else:
        result["note"] = "No daytime forecast hours are left for this date."
    unsafe_from = level_index(DEFAULT_SAFE_BELOW)
    for routine in member.routines:
        if WEEKDAYS[day.weekday()] not in routine.days_of_week:
            continue
        local = datetime.combine(day, routine.start_time, tzinfo=tz)
        hour = local.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
        risk = by_time.get(hour)
        item = {"activity": scrub(routine.activity), "local_time": routine.start_time.strftime("%H:%M")}
        if risk is None:
            item["status"] = "no_forecast" if local > now else "already_past"
        else:
            item.update(level=risk.level, status="unsafe" if level_index(risk.level) >= unsafe_from else "ok")
            if item["status"] == "unsafe" and result["best"]:
                b = result["best"][0]
                item["better_time"] = f"{b['start_local']}-{b['end_local']}"
        result["routines"].append(item)
    return result
