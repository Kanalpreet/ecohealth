"""Trip Health Plan builder and environment gathering (fake providers, no network, no DB)."""

import asyncio
from datetime import UTC, date, datetime, timedelta

import pytest

from app.services.environment.cache import CachedValue
from app.services.environment.models import ProviderFailure
from app.services.risk import ENGINE_VERSION, assess
from app.services.travel import plan_config as cfg
from app.services.travel.models import StopEnvironment
from app.services.travel.plan import build_plan, gather_environment, make_plan
from tests.unit.risk.helpers import load_scenario, make_snapshot
from tests.unit.travel.helpers import (
    D1,
    GOA,
    HEALTHY,
    LEH,
    NOW,
    PAPA,
    PRIYA,
    hospitals,
    leh_trip,
    normals,
    simple_trip,
)

pytestmark = pytest.mark.unit

LEH_ENVS = {
    1: StopEnvironment(normals=normals(27.0, 39.0), hospitals=hospitals(("Delhi Test Hospital", 28.62, 77.22))),
    2: StopEnvironment(normals=normals(-1.0, 20.0), hospitals=hospitals(("Leh Test Hospital", 34.165, 77.585),
                                                                         ("Far Hospital", 34.6, 77.58))),
    3: StopEnvironment(normals=normals(-6.0, 14.0), hospitals=hospitals()),
}


def plan_for(trip, envs=None, now=NOW):
    return build_plan(trip, envs if envs is not None else LEH_ENVS, now)


def level_rank(level):
    return cfg_levels().index(level)


def cfg_levels():
    from app.services.risk.risk_config import LEVEL_ORDER
    return LEVEL_ORDER


# ---- the Leh example (seasonal estimate) ----


def test_leh_plan_contract_fields():
    p = plan_for(leh_trip())
    body = p.model_dump(mode="json")
    for key in ("trip_id", "generated_at", "disclaimer", "travellers", "stops", "acclimatisation_notes",
                "packing_checklist", "warnings", "hospitals"):
        assert key in body
    assert p.plan_version == cfg.PLAN_VERSION and p.engine_version == ENGINE_VERSION
    assert p.generated_at == NOW and "not a diagnostic tool" in p.disclaimer
    assert all(isinstance(x, str) for x in p.warnings + p.acclimatisation_notes + p.packing_checklist)
    assert [s.place for s in p.stops] == ["Delhi", "Leh", "Pangong Tso"]
    assert [s.altitude_gain_m for s in p.stops] == [None, 3284.0, 725.0]


def test_papa_is_high_or_above_with_doctor_warning_and_priya_inhaler():
    p = plan_for(leh_trip())
    papa = next(t for t in p.travellers if t.name == "Papa")
    assert level_rank(papa.level) >= level_rank("High")
    assert "altitude" in papa.top_factors
    assert any(w.startswith("Papa: a doctor's check-up is recommended") for w in p.warnings)
    inhaler = next(i for i in p.checklist_details if i.item == "Inhaler and a spare")
    assert inhaler.member_ids == [PRIYA.member_id]
    assert "Rest 48 hours in Leh before going higher." in p.acclimatisation_notes
    assert p.altitude.risk_category == "high"


def test_cold_does_not_stack_fully_on_altitude_engine_1_2_0():
    # Calibration (engine 1.2.0): at Pangong cold is capped when altitude applies.
    p = plan_for(leh_trip())
    papa = next(t for t in p.travellers if t.name == "Papa")
    priya = next(t for t in p.travellers if t.name == "Priya")
    assert papa.level in ("Very High", "Dangerous")
    assert priya.level in ("High", "Very High")


def test_stop_level_is_worst_daily_level_and_trip_level_is_worst_stop():
    trip = leh_trip(travellers=(PAPA,))
    p = plan_for(trip)
    (papa,) = p.travellers
    for stop_item in papa.stops:
        stop = next(s for s in trip.stops if s.position == stop_item.position)
        snapshots = []
        # Re-score every day independently: the stop's level must be the maximum.
        from app.services.travel.plan import _StopScorer
        scorer = _StopScorer(stop, LEH_ENVS[stop.position], trip, NOW)
        daily = [scorer.score_day(PAPA.profile, d, collect=False).score for d in stop.dates]
        assert stop_item.score == max(daily)
        snapshots.append(daily)
    assert papa.score == max(s.score for s in papa.stops)
    assert papa.worst_stop_position == max(papa.stops, key=lambda s: s.score).position
    for stop in p.stops:
        assert stop.score == max(t_stop.score for t in p.travellers for t_stop in t.stops if t_stop.position == stop.position)


def test_seasonal_estimate_is_labelled_and_air_quality_not_guessed():
    p = plan_for(leh_trip())
    assert p.data_basis == "seasonal_estimate"
    assert cfg.SEASONAL_NOTE in p.notes
    for stop in p.stops:
        assert stop.data_basis == "seasonal_estimate" and stop.weather.estimate
        assert stop.air_quality.status == "not_available_yet" and stop.air_quality.max_aqi is None
        assert stop.air_quality.note == "Air quality forecast not available yet – will update closer to the trip."
        assert all(d.air_quality == "not_available_yet" for d in stop.days)
        assert "air_quality" in stop.missing_factors and "uv" in stop.missing_factors
    leh = p.stops[1]
    assert (leh.weather.min_c, leh.weather.max_c) == (-1.0, 20.0)
    assert any("cold nights expected (down to -1 °C, seasonal estimate)" in w for w in p.warnings)


def test_hospitals_nearest_first_with_notes():
    p = plan_for(leh_trip())
    names = [h.name for h in p.hospitals]
    assert names == ["Delhi Test Hospital", "Leh Test Hospital"]  # Far Hospital is 49 km away, but one within 30 km exists
    leh = p.hospitals[1]
    assert leh.stop_position == 2 and leh.place == "Leh" and leh.distance_km < 2 and leh.phone is None
    assert p.hospital_notes == ["No hospital is recorded in OpenStreetMap within 60 km of Pangong Tso."]


def test_data_freshness_lists_sources_per_stop():
    p = plan_for(leh_trip())
    providers = {(f.stop_position, f.provider) for f in p.data_freshness}
    assert (2, "open-meteo-historical") in providers and (2, "openstreetmap-overpass") in providers


def test_plan_is_deterministic():
    a = plan_for(leh_trip()).model_dump(mode="json")
    b = plan_for(leh_trip()).model_dump(mode="json")
    assert a == b


# ---- forecast basis (recorded Leh snapshot) ----


def test_forecast_days_use_the_risk_engine_hour_by_hour():
    snapshot = load_scenario("leh_recorded")  # generated 2026-11-27 09:28 UTC, 5 days hourly
    now = snapshot.generated_at
    start = date(2026, 11, 28)
    trip = simple_trip((34.15, 77.6, 3411.0), start=start, nights=2, travellers=(PAPA,), place="Leh")
    p = build_plan(trip, {1: StopEnvironment(snapshot=snapshot, hospitals=hospitals())}, now)
    (stop,) = p.stops
    assert stop.data_basis == "forecast" and all(d.data_basis == "forecast" for d in stop.days)
    assert stop.air_quality.status == "forecast" and stop.air_quality.max_aqi is not None
    assert stop.weather.max_uv is not None and not stop.weather.estimate
    # The stop's score equals the worst hourly travel-context assessment of those days.
    from app.services.travel import season
    hours = [h for d in (start, start + timedelta(days=1), start + timedelta(days=2))
             for h in season.hours_of_day(d, "Asia/Kolkata") if h in {pt.time for pt in snapshot.weather.hourly}]
    snap = snapshot.model_copy(update={"elevation_m": 3411.0})
    assert p.travellers[0].score == max(assess(PAPA.profile, snap, at_time=h, context="travel").score for h in hours)


def test_mixed_forecast_and_estimate_is_labelled_estimate():
    snapshot = load_scenario("leh_recorded")
    trip = simple_trip((34.15, 77.6, 3411.0), start=date(2026, 11, 29), nights=6, place="Leh")
    p = build_plan(trip, {1: StopEnvironment(snapshot=snapshot, normals=normals(-12.0, 3.0))}, snapshot.generated_at)
    (stop,) = p.stops
    bases = [d.data_basis for d in stop.days]
    assert bases[0] == "forecast" and bases[-1] == "seasonal_estimate"
    assert stop.data_basis == "seasonal_estimate"
    assert stop.air_quality.status == "forecast" and stop.air_quality.note == cfg.AIR_NOT_AVAILABLE_YET


def test_poor_air_forecast_adds_n95():
    smog = make_snapshot(generated_at=NOW, past_hours=24, future_hours=96, pm25=180.0, pm10=300.0, temperature=15.0)
    trip = simple_trip((28.61, 77.21, 216.0), start=NOW.date(), nights=2, place="Delhi")
    p = build_plan(trip, {1: StopEnvironment(snapshot=smog)}, NOW)
    assert "N95 masks" in p.packing_checklist
    assert any("air quality forecast is" in w for w in p.warnings)


# ---- degraded data ----


def test_all_data_unavailable_still_gives_altitude_warnings_checklist():
    p = build_plan(leh_trip(), {}, NOW)
    assert p.data_basis == "unavailable" and cfg.ALL_DATA_UNAVAILABLE in p.notes
    assert all(s.data_basis == "unavailable" for s in p.stops)
    papa = next(t for t in p.travellers if t.name == "Papa")
    assert papa.level_basis == "altitude_only" and level_rank(papa.level) >= level_rank("High")
    assert p.acclimatisation_notes and p.packing_checklist
    assert any("doctor's check-up" in w for w in p.warnings)
    assert len(p.hospital_notes) == 3 and p.hospitals == []


def test_lowland_stop_without_data_has_no_level():
    p = build_plan(simple_trip(GOA, travellers=(HEALTHY,)), {}, NOW)
    (stop,) = p.stops
    assert stop.level is None and p.travellers[0].level is None and p.travellers[0].level_basis == "no_data"


def test_trip_without_travellers():
    trip = leh_trip(travellers=())
    p = build_plan(trip, LEH_ENVS, NOW)
    assert p.travellers == [] and all(s.level is None for s in p.stops)
    assert "Pulse oximeter" in p.packing_checklist  # trip-level rules still apply
    assert any("no travellers" in n for n in p.notes)


# ---- gathering with a fake environment ----


class FakeEnv:
    def __init__(self, fail=(), slow=()):
        self.fail, self.slow = set(fail), set(slow)
        self.calls: list[str] = []

    async def _maybe(self, name, value):
        self.calls.append(name)
        if name in self.slow:
            await asyncio.sleep(5)
        if name in self.fail:
            raise ConnectionError("down")
        return value

    async def get_snapshot(self, lat, lon):
        return await self._maybe("snapshot", load_scenario("leh_recorded"))

    async def get_climate_normals(self, lat, lon):
        return await self._maybe("normals", normals(-3.0, 18.0))

    async def get_hospitals(self, lat, lon):
        return await self._maybe("hospitals", hospitals(("Leh Test Hospital", 34.165, 77.585)))

    async def get_elevations(self, points):
        return await self._maybe("elevations", [3500.0 for _ in points])


def run(coro):
    return asyncio.run(coro)


def test_gather_skips_forecast_for_trips_beyond_the_horizon():
    env = FakeEnv()
    envs = run(gather_environment(env, simple_trip(LEH, place="Leh"), NOW))
    assert "snapshot" not in env.calls and {"normals", "hospitals"} <= set(env.calls)
    assert envs[1].normals.value is not None


def test_gather_fills_missing_elevation():
    env = FakeEnv()
    trip = simple_trip((34.16, 77.58, None), place="Leh")
    p = run(make_plan(env, trip, NOW))
    assert p.stops[0].elevation_m == 3500.0 and "elevations" in env.calls


def test_provider_failures_degrade_gracefully():
    env = FakeEnv(fail={"normals", "hospitals", "elevations"})
    p = run(make_plan(env, simple_trip((34.16, 77.58, None), travellers=(PAPA,), place="Leh"), NOW))
    assert p.data_basis == "unavailable" and p.hospitals == []
    assert "Hospital information is temporarily unavailable for Leh. Please try again later." in p.hospital_notes
    assert any("seasonal estimate for Leh is temporarily unavailable" in n for n in p.stops[0].notes)


def test_provider_timeouts_are_bounded(monkeypatch):
    monkeypatch.setattr(cfg, "PROVIDER_TIMEOUT_SECONDS", 0.05)
    env = FakeEnv(slow={"hospitals"})
    p = run(make_plan(env, simple_trip(LEH, place="Leh"), NOW))
    assert p.hospitals == [] and p.stops[0].data_basis == "seasonal_estimate"


def test_failed_cached_value_counts_as_unavailable():
    failed = CachedValue(failure=ProviderFailure(provider="open-meteo-historical", kind="unavailable", reason="timeout"))
    p = build_plan(simple_trip(LEH, place="Leh"), {1: StopEnvironment(normals=failed)}, NOW)
    assert p.stops[0].data_basis == "unavailable"


def test_no_environment_service():
    p = run(make_plan(None, leh_trip(), NOW))
    assert p.data_basis == "unavailable" and p.acclimatisation_notes


def test_include_hospitals_false_skips_the_call():
    env = FakeEnv()
    run(make_plan(env, simple_trip(LEH, place="Leh"), NOW, include_hospitals=False))
    assert "hospitals" not in env.calls


def test_now_in_utc_and_local_dates():
    late = datetime(2026, 11, 29, 20, 0, tzinfo=UTC)  # already 30 Nov in IST
    p = build_plan(simple_trip(LEH, start=D1, place="Leh"), {}, late)
    assert p.generated_at == late
