"""Today's outlook (GET /dashboard/outlook). Deterministic: risk engine + config, no LLM.

- members: best hours (find_safe_hours) and hours to avoid (High+ runs) for the rest of
  today's daytime (tomorrow once today's daytime is over);
- grap: Delhi-NCR homes only; stage derived from the 24-hour mean CPCB AQI;
- ventilation: windows closed while outdoor AQI is Poor+, else the cleanest hours (AQI <= 100);
- season: by month (config.SEASONS);
- data: every value shown, with its source, model or station, distance and time.
"""

from datetime import UTC, datetime, timedelta
from statistics import fmean
from zoneinfo import ZoneInfo

from app.ai.tools.safe_hours import DAY_END_HOUR, DAY_START_HOUR, find_safe_hours
from app.services.environment.models import EnvironmentSnapshot
from app.services.proactive import config as cfg
from app.services.proactive.rules import FACTOR_WORDS, HouseholdMember, aqi_series, hour_floor
from app.services.risk import hourly_assessment
from app.services.risk import factors as fx
from app.services.risk import risk_config as rcfg

ONE_HOUR = timedelta(hours=1)
MAX_AVOID = 3
AIR_MODEL = "Open-Meteo Air Quality"
WEATHER_MODEL = "Open-Meteo Forecast"


def _iso(dt: datetime, tz: ZoneInfo) -> str:
    return dt.astimezone(tz).isoformat(timespec="minutes")


def _from_z(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def outlook_day(now: datetime, tz: ZoneInfo):
    local = now.astimezone(tz)
    return local.date() if local.hour < DAY_END_HOUR - 1 else (local + timedelta(days=1)).date()


def member_outlook(m: HouseholdMember, snapshot: EnvironmentSnapshot, timezone: str, now: datetime) -> dict:
    tz = ZoneInfo(timezone)
    day = outlook_day(now, tz)
    safe = find_safe_hours(m.as_input(), snapshot, timezone, day, now)
    best = [{"start": _iso(_from_z(b["start"]), tz), "end": _iso(_from_z(b["end"]), tz), "reason": b["reason"]}
            for b in safe["best"] if fx.level_index(b["level"]) < fx.level_index(cfg.HIGH_LEVEL)]  # never "best" at High+
    hours = [h for h in hourly_assessment(m.profile, snapshot, hours=48, start=now)
             if h.time.astimezone(tz).date() == day and DAY_START_HOUR <= h.time.astimezone(tz).hour < DAY_END_HOUR]
    avoid, run = [], []
    high = fx.level_index(cfg.HIGH_LEVEL)
    for h in hours + [None]:
        if h is not None and fx.level_index(h.level) >= high and (not run or h.time == run[-1].time + ONE_HOUR):
            run.append(h)
            continue
        if run:
            worst = max((x.level for x in run), key=fx.level_index)
            factors = list(dict.fromkeys(FACTOR_WORDS.get(x.top_factors[0], x.top_factors[0])
                                         for x in run if x.top_factors))
            avoid.append({"start": _iso(run[0].time, tz), "end": _iso(run[-1].time + ONE_HOUR, tz),
                          "reason": f"{worst} risk" + (f", mainly {', '.join(factors)}" if factors else "")})
            run = []
        if h is not None and fx.level_index(h.level) >= high:
            run = [h]
    return {"member_id": m.id, "name": m.name, "date": day.isoformat(), "best": best, "avoid": avoid[:MAX_AVOID]}


def in_ncr(lat: float, lon: float) -> bool:
    b = cfg.NCR_BBOX
    return b["lat_min"] <= lat <= b["lat_max"] and b["lon_min"] <= lon <= b["lon_max"]


def daily_aqi(snapshot: EnvironmentSnapshot, now: datetime) -> float | None:
    """CPCB-style 24-hour mean AQI (needs >= 16 hourly values, risk_config)."""
    if snapshot.air_quality is None:
        return None
    end = hour_floor(now) + ONE_HOUR
    window = [p for p in snapshot.air_quality.hourly if end - timedelta(hours=rcfg.AQI_AVERAGING_HOURS) <= p.time < end]
    pm25 = [p.pm2_5 for p in window if p.pm2_5 is not None]
    pm10 = [p.pm10 for p in window if p.pm10 is not None]
    enough = rcfg.AQI_MIN_HOURS_FOR_24H_MEAN
    aqi = fx.cpcb_aqi(fmean(pm25) if len(pm25) >= enough else None, fmean(pm10) if len(pm10) >= enough else None)
    return round(aqi[0]) if aqi else None


def grap(lat: float, lon: float, snapshot: EnvironmentSnapshot, now: datetime) -> dict | None:
    if not in_ncr(lat, lon):
        return None
    aqi = daily_aqi(snapshot, now)
    if aqi is None:
        return None
    for above, stage, label in cfg.GRAP_STAGES:
        if aqi > above:
            return {"stage": stage, "label": label, "note": cfg.GRAP_NOTE, "aqi_24h": aqi}
    return {"stage": 0, "label": cfg.GRAP_NONE_LABEL, "note": cfg.GRAP_NOTE, "aqi_24h": aqi}


def ventilation(snapshot: EnvironmentSnapshot, now: datetime, tz: ZoneInfo) -> dict | None:
    series = aqi_series(snapshot, hour_floor(now), cfg.LOOKAHEAD_HOURS + 1)
    if not series:
        return None
    current = series[0][1]
    if current > cfg.AQI_BAD_ABOVE:
        return {"advice": cfg.VENTILATION_CLOSED.format(aqi=current), "open_windows": []}
    awake = [p for p in series if cfg.VENTILATION_HOURS[0] <= p[0].astimezone(tz).hour < cfg.VENTILATION_HOURS[1]]
    runs, run = [], []
    for p in awake:
        if p[1] <= cfg.AQI_GOOD_MAX and (not run or p[0] == run[-1][0] + ONE_HOUR):
            run.append(p)
        else:
            if run:
                runs.append(run)
            run = [p] if p[1] <= cfg.AQI_GOOD_MAX else []
    if run:
        runs.append(run)
    if not runs:
        return {"advice": cfg.VENTILATION_MODERATE.format(hours=cfg.LOOKAHEAD_HOURS), "open_windows": []}
    cleanest = sorted(runs, key=lambda r: fmean(p[1] for p in r))[:cfg.VENTILATION_MAX_WINDOWS]
    windows = [{"start": _iso(r[0][0], tz), "end": _iso(r[-1][0] + ONE_HOUR, tz)} for r in sorted(cleanest)]
    return {"advice": cfg.VENTILATION_OPEN, "open_windows": windows}


def season(now: datetime, tz: ZoneInfo) -> dict:
    key = cfg.season_for(now.astimezone(tz).month)
    s = cfg.SEASONS[key]
    return {"key": key, "title": s["title"], "tips": list(s["tips"]), "source_ids": list(s["sources"])}


def data_points(snapshot: EnvironmentSnapshot, now: datetime) -> list[dict]:
    out: list[dict] = []

    def add(metric, value, unit, source, station_or_model, as_of, distance_km=None):
        if value is not None:
            out.append({"metric": metric, "value": round(float(value), 1), "unit": unit, "source": source,
                        "station_or_model": station_or_model, "distance_km": distance_km,
                        "as_of": as_of.astimezone(UTC).isoformat().replace("+00:00", "Z")})

    series = aqi_series(snapshot, hour_floor(now), 1)
    if series:
        add("aqi", series[0][1], f"CPCB AQI ({series[0][2]})", AIR_MODEL, "CAMS model, AQI computed from PM", series[0][0])
    aq = snapshot.air_quality
    if aq is not None and aq.current is not None:
        add("pm2_5", aq.current.pm2_5, "µg/m³", AIR_MODEL, "CAMS model", aq.current.time)
        add("pm10", aq.current.pm10, "µg/m³", AIR_MODEL, "CAMS model", aq.current.time)
    if snapshot.stations is not None:
        station = next((s for s in snapshot.stations.stations if s.has_fresh_data), None)
        if station is not None:
            source = "OpenAQ" + (f" ({station.data_owner})" if station.data_owner else "")
            for metric, m in (("pm2_5", station.pm2_5), ("pm10", station.pm10)):
                if m is not None and not m.is_stale:
                    add(metric, m.value, "µg/m³", source, station.name, m.measured_at, round(station.distance_km, 1))
    w = snapshot.weather
    if w is not None and w.current is not None:
        c = w.current
        add("temperature", c.temperature_c, "°C", WEATHER_MODEL, "Weather model", c.observed_at)
        add("feels_like", c.apparent_temperature_c, "°C", WEATHER_MODEL, "Weather model", c.observed_at)
        add("humidity", c.relative_humidity_pct, "%", WEATHER_MODEL, "Weather model", c.observed_at)
        add("uv_index", c.uv_index, "UV index", WEATHER_MODEL, "Weather model", c.observed_at)
    return out


def build_outlook(members: list[HouseholdMember], snapshot: EnvironmentSnapshot, timezone: str,
                  lat: float, lon: float, now: datetime) -> dict:
    tz = ZoneInfo(timezone)
    return {
        "timezone": timezone,
        "generated_at": now.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "members": [member_outlook(m, snapshot, timezone, now) for m in members],
        "grap": grap(lat, lon, snapshot, now),
        "ventilation": ventilation(snapshot, now, tz),
        "season": season(now, tz),
        "data": data_points(snapshot, now),
    }
