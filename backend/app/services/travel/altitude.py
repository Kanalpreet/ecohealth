"""Altitude analysis of a trip: sleeping elevation per night, daily gain, ascent flags.

Pure functions (no I/O). Rules and sources: plan_config.py (WMS 2019, CDC, Ladakh).
Sleeping elevation matters most for altitude illness (WMS 2019), so the checks work on
NIGHTS: the stop where the night of date d is spent is the stop with
arrive_date <= d < leave_date. A stop with arrive_date == leave_date is a day visit.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal

from app.services.environment.overpass import distance_km
from app.services.travel import plan_config as cfg
from app.services.travel.models import StopInput

Severity = Literal["info", "caution", "high"]
RiskCategory = Literal["none", "low", "moderate", "high"]


@dataclass(frozen=True)
class Night:
    date: date
    stop_position: int
    place: str
    sleeping_elevation_m: float | None
    gain_m: float | None  # vs the previous night (or the trip's starting point)


@dataclass(frozen=True)
class AltitudeFlag:
    code: str  # rapid_ascent | direct_arrival_high_altitude | rest_day_needed | leh_rest_too_short | high_day_visit
    severity: Severity
    date: date
    stop_position: int
    message: str
    source: str


@dataclass
class AltitudeAnalysis:
    nights: list[Night]
    flags: list[AltitudeFlag]
    notes: list[str]  # acclimatisation notes (plain strings, unique)
    max_elevation_m: float | None  # highest stop (sleeping or not)
    max_sleeping_elevation_m: float | None
    risk_category: RiskCategory
    baseline_elevation_m: float | None  # where the trip starts (None = unknown, assumed low)
    unknown_elevation_stops: list[int] = field(default_factory=list)

    @property
    def high_altitude(self) -> bool:
        return self.max_elevation_m is not None and self.max_elevation_m > cfg.ALTITUDE_RISK_START_M


def _m(value: float) -> str:
    return f"{round(value):,} m"


def sleeping_nights(stops: list[StopInput], start: date, end: date) -> list[Night]:
    """One entry per night from start_date to the night before end_date (the last day has no night).
    Nights not covered by any stop are skipped."""
    nights: list[Night] = []
    previous: float | None = None
    have_previous = False
    day = start
    while day < end:
        stop = next((s for s in stops if s.arrive_date <= day < s.leave_date), None)
        if stop is not None:
            gain = None
            if have_previous and previous is not None and stop.elevation_m is not None:
                gain = stop.elevation_m - previous
            nights.append(Night(day, stop.position, stop.place, stop.elevation_m, gain))
            previous, have_previous = stop.elevation_m, True
        day += timedelta(days=1)
    return nights


def baseline_elevation(stops: list[StopInput], nights: list[Night]) -> float | None:
    """The starting point: the first stop if it is left before (or without) a night there,
    e.g. Delhi in Delhi -> Leh. If the trip's first night is at the first stop, where the
    travellers came from is unknown (None) and is assumed to be low altitude (conservative)."""
    if not stops:
        return None
    first = stops[0]
    if nights and nights[0].stop_position == first.position:
        return None
    return first.elevation_m


def _with_baseline(nights: list[Night], baseline: float | None) -> list[Night]:
    if not nights or nights[0].gain_m is not None:
        return nights
    first = nights[0]
    gain = first.sleeping_elevation_m - baseline if (baseline is not None and first.sleeping_elevation_m is not None) else None
    return [Night(first.date, first.stop_position, first.place, first.sleeping_elevation_m, gain), *nights[1:]]


def _in_leh(stop: StopInput) -> bool:
    return distance_km(stop.lat, stop.lon, cfg.LEH_LAT, cfg.LEH_LON) <= cfg.LEH_RADIUS_KM


def analyse(stops: list[StopInput], start: date, end: date) -> AltitudeAnalysis:
    nights = sleeping_nights(stops, start, end)
    baseline = baseline_elevation(stops, nights)
    nights = _with_baseline(nights, baseline)
    by_position = {s.position: s for s in stops}
    flags: list[AltitudeFlag] = []
    category_points: list[RiskCategory] = []

    previous: float | None = baseline  # None = unknown origin, assumed low
    previous_known = baseline is not None
    rest_before = False  # previous night was a rest night at altitude
    ascent_streak = 0
    for night in nights:
        elev = night.sleeping_elevation_m
        if elev is None:
            previous, previous_known, rest_before, ascent_streak = None, False, False, 0
            continue
        prev_low = (not previous_known) or (previous is not None and previous < cfg.ALTITUDE_RISK_START_M)
        gain = (elev - previous) if (previous_known and previous is not None) else None

        # WMS: > 500 m/day increase in sleeping elevation above 3,000 m.
        big_gain = (gain is None and prev_low) or (gain is not None and gain > cfg.MAX_DAILY_SLEEP_GAIN_M)
        rapid = elev > cfg.STAGED_ASCENT_ABOVE_M and big_gain
        if rapid:
            if gain is not None:
                text = (f"{night.place}: sleeping elevation rises by {_m(gain)} in one day "
                        f"({_m(previous)} → {_m(elev)}). Above 3,000 m, aim for no more than about 500 m per day.")
            else:
                text = (f"{night.place}: first night at {_m(elev)} after arriving from lower altitude. "
                        "Above 3,000 m, aim for no more than about 500 m of sleeping elevation gain per day.")
            flags.append(AltitudeFlag("rapid_ascent", "high", night.date, night.stop_position, text, cfg.SOURCE_WMS))
            category_points.append("moderate" if rest_before and not prev_low else "high")

        # Arriving directly at high altitude (e.g. flying into Leh). OWN JUDGEMENT threshold.
        if prev_low and elev >= cfg.DIRECT_ARRIVAL_HIGH_RISK_M:
            flags.append(AltitudeFlag(
                "direct_arrival_high_altitude", "high", night.date, night.stop_position,
                f"{night.place} ({_m(elev)}) is reached directly from low altitude: a high risk of altitude "
                "illness. Plan rest days on arrival.",
                f"{cfg.SOURCE_WMS}; {cfg.SOURCE_LADAKH}",
            ))
            category_points.append("high")
        elif prev_low and elev > cfg.ONE_DAY_HIGH_M:
            category_points.append("high")  # WMS: > 3,500 m in one day
        elif prev_low and elev > cfg.ONE_DAY_MODERATE_M:
            category_points.append("moderate")  # WMS: > 2,800 m in one day

        # Rest day every 3-4 days while ascending above 3,000 m.
        ascending = elev > cfg.STAGED_ASCENT_ABOVE_M and gain is not None and gain >= cfg.ASCENT_DAY_MIN_GAIN_M
        ascent_streak = ascent_streak + 1 if ascending or (rapid and gain is None) else 0
        if ascent_streak == cfg.MAX_ASCENT_DAYS_WITHOUT_REST + 1:
            flags.append(AltitudeFlag(
                "rest_day_needed", "caution", night.date, night.stop_position,
                f"{night.place}: {ascent_streak} days of climbing in a row above 3,000 m without a rest day. "
                "Plan a rest day (no gain in sleeping elevation) every 3–4 days.",
                cfg.SOURCE_WMS,
            ))
            category_points.append("moderate")

        rest_before = gain is not None and gain < cfg.ASCENT_DAY_MIN_GAIN_M and elev > cfg.ALTITUDE_RISK_START_M
        previous, previous_known = elev, True

    notes: list[str] = []
    # Ladakh 48-hour rule: arriving in Leh from low altitude.
    for night_index, night in enumerate(nights):
        stop = by_position[night.stop_position]
        if not _in_leh(stop) or night.sleeping_elevation_m is None:
            continue
        before = nights[night_index - 1].sleeping_elevation_m if night_index > 0 else baseline
        if before is not None and before >= cfg.ALTITUDE_RISK_START_M:
            continue
        if night_index > 0 and nights[night_index - 1].stop_position == night.stop_position:
            continue  # not the arrival night
        if cfg.NOTE_LEH_REST not in notes:
            notes.append(cfg.NOTE_LEH_REST)
        higher = next(
            (s for s in stops if s.position > stop.position and s.elevation_m is not None
             and s.elevation_m > night.sleeping_elevation_m + cfg.ASCENT_DAY_MIN_GAIN_M),
            None,
        )
        if higher is not None and (higher.arrive_date - stop.arrive_date).days < cfg.LEH_REST_DAYS:
            flags.append(AltitudeFlag(
                "leh_rest_too_short", "high", higher.arrive_date, higher.position,
                f"Less than 48 hours in {stop.place} before going higher to {higher.place} ({_m(higher.elevation_m)}). "
                "Rest 48 hours in Leh first.",
                cfg.SOURCE_LADAKH,
            ))
            category_points.append("high")

    # Day visits above 2,500 m (no night there).
    for stop in stops:
        if stop.arrive_date == stop.leave_date and stop.elevation_m is not None and stop.elevation_m > cfg.ALTITUDE_RISK_START_M:
            flags.append(AltitudeFlag(
                "high_day_visit", "info", stop.arrive_date, stop.position,
                f"Day visit to {stop.place} ({_m(stop.elevation_m)}): sleeping elevation matters most, "
                "but watch for signs of altitude illness.",
                cfg.SOURCE_WMS,
            ))

    known = [s.elevation_m for s in stops if s.elevation_m is not None]
    sleeping = [n.sleeping_elevation_m for n in nights if n.sleeping_elevation_m is not None]
    max_elevation = max(known) if known else None
    max_sleeping = max(sleeping) if sleeping else None

    if max_sleeping is not None and max_sleeping > cfg.STAGED_ASCENT_ABOVE_M:
        notes.append(cfg.NOTE_STAGED_ASCENT)
    for flag in flags:
        if flag.severity != "info" and flag.message not in notes:
            notes.append(flag.message)
    if max_elevation is not None and max_elevation > cfg.ALTITUDE_RISK_START_M:
        notes.append(cfg.NOTE_SYMPTOMS)
    unknown = [s.position for s in stops if s.elevation_m is None]
    for position in unknown:
        notes.append(f"Elevation is not available for {by_position[position].place}, so the altitude checks for it are incomplete.")

    return AltitudeAnalysis(
        nights=nights,
        flags=flags,
        notes=list(dict.fromkeys(notes)),
        max_elevation_m=max_elevation,
        max_sleeping_elevation_m=max_sleeping,
        risk_category=_category(max_elevation, category_points),
        baseline_elevation_m=baseline,
        unknown_elevation_stops=unknown,
    )


def _category(max_elevation: float | None, points: list[RiskCategory]) -> RiskCategory:
    """Simplified WMS 2019 risk categories (no AMS history is known, so none is assumed)."""
    if max_elevation is None or max_elevation <= cfg.ALTITUDE_RISK_START_M:
        return "none"
    order: list[RiskCategory] = ["low", "moderate", "high"]
    return max(points, key=order.index) if points else "low"


def stop_gains(stops: list[StopInput]) -> dict[int, float | None]:
    """Per stop: elevation change from the previous stop (None for the first or if unknown)."""
    gains: dict[int, float | None] = {}
    for previous, stop in zip([None, *stops[:-1]], stops, strict=True):
        if previous is None or previous.elevation_m is None or stop.elevation_m is None:
            gains[stop.position] = None
        else:
            gains[stop.position] = round(stop.elevation_m - previous.elevation_m, 1)
    return gains
