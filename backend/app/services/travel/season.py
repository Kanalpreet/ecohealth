"""Which data describes a stop's day (forecast, seasonal estimate, unavailable), and the
seasonal tables (mosquito season). Pure functions; rules in plan_config.py.
"""

from collections import Counter
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from app.services.environment.models import (
    ClimateDay,
    ClimateNormals,
    EnvironmentSnapshot,
    HourlyForecastPoint,
    ProviderSource,
    WeatherForecast,
)
from app.services.travel import plan_config as cfg

DataBasis = Literal["forecast", "seasonal_estimate", "unavailable"]
_BASIS_ORDER: tuple[DataBasis, ...] = ("forecast", "seasonal_estimate", "unavailable")


def horizon_dates(today: date) -> set[date]:
    """Calendar days the provider forecasts can cover (today + 4 days)."""
    return {today + timedelta(days=i) for i in range(cfg.FORECAST_DAYS)}


def forecast_dates(snapshot: EnvironmentSnapshot | None, timezone: str) -> set[date]:
    """Local dates with enough hourly weather points (temperature) to count as forecast."""
    if snapshot is None or snapshot.weather is None:
        return set()
    zone = ZoneInfo(timezone)
    counts = Counter(p.time.astimezone(zone).date() for p in snapshot.weather.hourly if p.temperature_c is not None)
    return {d for d, n in counts.items() if n >= cfg.FORECAST_MIN_HOURS_PER_DAY}


def air_dates(snapshot: EnvironmentSnapshot | None, timezone: str) -> set[date]:
    """Local dates with at least one hourly PM value in the air-quality forecast."""
    if snapshot is None or snapshot.air_quality is None:
        return set()
    zone = ZoneInfo(timezone)
    return {
        p.time.astimezone(zone).date()
        for p in snapshot.air_quality.hourly
        if p.pm2_5 is not None or p.pm10 is not None
    }


def hours_of_day(day: date, timezone: str) -> list[datetime]:
    """UTC hour starts whose local time falls on `day` (handles DST: 23-25 hours)."""
    zone = ZoneInfo(timezone)
    start = datetime.combine(day, time(0), tzinfo=zone).astimezone(UTC)
    end = datetime.combine(day + timedelta(days=1), time(0), tzinfo=zone).astimezone(UTC)
    hours, t = [], start.replace(minute=0, second=0, microsecond=0)
    while t < end:
        if t >= start:
            hours.append(t)
        t += timedelta(hours=1)
    return hours


def climate_day(normals: ClimateNormals | None, day: date) -> ClimateDay | None:
    """The seasonal average for a calendar day (29 Feb falls back to 28 Feb)."""
    if normals is None:
        return None
    index = {(d.month, d.day): d for d in normals.days}
    def usable(d: ClimateDay | None) -> bool:
        return d is not None and (d.min_c is not None or d.max_c is not None)

    found = index.get((day.month, day.day))
    if not usable(found) and (day.month, day.day) == (2, 29):
        found = index.get((2, 28))  # leap day: only one year in five has it
    return found if usable(found) else None


def day_basis(day: date, forecast: set[date], normals: ClimateNormals | None) -> DataBasis:
    if day in forecast:
        return "forecast"
    if climate_day(normals, day) is not None:
        return "seasonal_estimate"
    return "unavailable"


def stop_basis(days: Iterable[DataBasis]) -> DataBasis:
    """forecast only if every day is forecast; seasonal_estimate if any day is an estimate
    (estimates are always labelled); unavailable if no day has weather data."""
    values = set(days)
    if not values or values == {"unavailable"}:
        return "unavailable"
    if "seasonal_estimate" in values:
        return "seasonal_estimate"
    return "forecast"


def seasonal_snapshot(
    climate: ClimateDay, day: date, timezone: str, elevation_m: float | None, now: datetime,
    source: ProviderSource | None,
) -> tuple[EnvironmentSnapshot, list[datetime]]:
    """A labelled stand-in snapshot so the EXISTING risk engine can score a typical day:
    two hourly points (local 15:00 = mean maximum, local 05:00 = mean minimum), no
    humidity, no UV, no air quality (those factors are reported as missing).
    Returns the snapshot and the times to assess."""
    zone = ZoneInfo(timezone)
    points, times = [], []
    for hour, value in ((cfg.SEASONAL_MIN_LOCAL_HOUR, climate.min_c), (cfg.SEASONAL_MAX_LOCAL_HOUR, climate.max_c)):
        if value is None:
            continue
        t = datetime.combine(day, time(hour), tzinfo=zone).astimezone(UTC).replace(minute=0)
        points.append(HourlyForecastPoint(time=t, temperature_c=value))
        times.append(t)
    snapshot = EnvironmentSnapshot(
        latitude=0.0,
        longitude=0.0,
        generated_at=now,
        weather=WeatherForecast(current=None, hourly=sorted(points, key=lambda p: p.time), daily=[]),
        elevation_m=elevation_m,
        sources={"open-meteo-historical": source} if source is not None else {},
    )
    return snapshot, times


def mosquito_season(lat: float, lon: float, elevation_m: float | None, days: Iterable[date]) -> str | None:
    """The region name if any of the days falls in its mosquito season (static table)."""
    months = {d.month for d in days}
    for region, (lat_min, lat_max, lon_min, lon_max), season, below_m in cfg.MOSQUITO_SEASONS:
        in_box = lat_min <= lat <= lat_max and lon_min <= lon <= lon_max
        low_enough = elevation_m is None or elevation_m < below_m
        if in_box and low_enough and months & set(season):
            return region
    return None
