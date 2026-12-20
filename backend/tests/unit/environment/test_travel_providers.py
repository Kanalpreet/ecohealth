"""Travel Mode providers: Open-Meteo historical (seasonal estimate) and Overpass hospitals.

Saved JSON fixtures served by httpx.MockTransport; no network, no real sleeping.
"""

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.services.environment.cache import CachedEnvironmentService, CachePolicy, decode, encode
from app.services.environment.errors import ProviderResponseError, ProviderUnavailableError
from app.services.environment.models import ClimateNormals, HospitalReport
from app.services.environment.open_meteo import OpenMeteoHistoricalClient
from app.services.environment.overpass import USER_AGENT, OverpassHospitalsClient, build_query, distance_km
from tests.unit.environment.conftest import Recorder, load, run, sequence
from tests.unit.environment.test_cache import FakeClock, FakeStore

pytestmark = pytest.mark.unit

ARCHIVE = "/v1/archive"
OVERPASS = "/api/interpreter"
LEH = (34.15, 77.6)
NOW = datetime(2026, 11, 29, 6, 0, tzinfo=UTC)
HIST, OSM = "open-meteo-historical", "openstreetmap-overpass"


def historical(make_http, body, clock=lambda: NOW):
    rec = Recorder({ARCHIVE: body})
    client = OpenMeteoHistoricalClient(make_http(HIST, rec), clock=clock)
    return rec, client


def hospitals(make_http, handler):
    rec = Recorder({OVERPASS: handler})
    return rec, OverpassHospitalsClient(make_http(OSM, rec))


# ---- Historical (seasonal estimate) ----


def test_historical_requests_last_5_complete_years_in_utc(make_http):
    rec, client = historical(make_http, load("openmeteo_archive"))
    run(client.get_climate_normals(*LEH))
    params = rec.requests[0].url.params
    assert (params["start_date"], params["end_date"]) == ("2021-01-01", "2025-12-31")
    assert params["timezone"] == "GMT"
    assert params["daily"] == "temperature_2m_max,temperature_2m_min,precipitation_sum"
    assert client.years() == [2021, 2022, 2023, 2024, 2025]


def test_historical_averages_each_calendar_day(make_http):
    _, client = historical(make_http, load("openmeteo_archive"))
    normals = run(client.get_climate_normals(*LEH))
    days = {(d.month, d.day): d for d in normals.days}
    june10 = days[(6, 10)]
    assert (june10.max_c, june10.min_c, june10.years) == (22.0, 6.0, 5)  # means of 20..24 and 4..8
    assert june10.precipitation_mm == 1.0  # mean of 0, .5, 1, 1.5, 2


def test_historical_missing_and_implausible_values_are_dropped(make_http):
    _, client = historical(make_http, load("openmeteo_archive"))
    normals = run(client.get_climate_normals(*LEH))
    days = {(d.month, d.day): d for d in normals.days}
    assert days[(6, 12)].max_c == 21.5  # 2025 max is null: mean of 20..23
    assert days[(6, 11)].min_c == 6.0 and days[(6, 11)].years == 5  # 2023 -999 removed: mean of 4, 5, 7, 8
    assert any("implausible temperature_c" in w for w in normals.warnings)


def test_historical_day_with_too_few_years_has_no_mean(make_http):
    _, client = historical(make_http, load("openmeteo_archive"))
    normals = run(client.get_climate_normals(*LEH))
    leap = next(d for d in normals.days if (d.month, d.day) == (2, 29))
    assert leap.years == 1 and leap.min_c is None and leap.max_c is None


@pytest.mark.parametrize("change, message", [
    (lambda b: b["daily_units"].update(temperature_2m_max="°F"), "unexpected unit"),
    (lambda b: b["daily"]["precipitation_sum"].pop(), "different lengths"),
    (lambda b: b.update(utc_offset_seconds=19800), "not in UTC"),
    (lambda b: b["daily"].pop("temperature_2m_min"), "invalid response"),
])
def test_historical_contract_violations_are_rejected(make_http, change, message):
    body = load("openmeteo_archive")
    change(body)
    _, client = historical(make_http, body)
    with pytest.raises(ProviderResponseError, match=message):
        run(client.get_climate_normals(*LEH))


def test_historical_without_any_temperature_is_rejected(make_http):
    body = load("openmeteo_archive")
    n = len(body["daily"]["time"])
    body["daily"]["temperature_2m_max"] = [None] * n
    body["daily"]["temperature_2m_min"] = [None] * n
    _, client = historical(make_http, body)
    with pytest.raises(ProviderResponseError, match="no usable daily temperatures"):
        run(client.get_climate_normals(*LEH))


def test_historical_retries_5xx_then_succeeds(make_http, fake_sleep):
    handler = sequence(httpx.Response(503), httpx.Response(200, json=load("openmeteo_archive")))
    rec, client = historical(make_http, handler)
    assert run(client.get_climate_normals(*LEH)).days
    assert len(rec.calls(ARCHIVE)) == 2 and fake_sleep.delays == [0.5]


def test_historical_gives_up_after_3_attempts(make_http):
    _, client = historical(make_http, sequence(httpx.Response(500)))
    with pytest.raises(ProviderUnavailableError, match="HTTP 500 after 3 attempts"):
        run(client.get_climate_normals(*LEH))


# ---- Overpass hospitals ----


def test_overpass_parses_nodes_and_ways_sorted_by_distance(make_http):
    rec, client = hospitals(make_http, load("overpass_hospitals"))
    report = run(client.get_hospitals(*LEH))
    names = [h.name for h in report.hospitals]
    # unnamed node and the relation without coordinates are skipped; the duplicate way once
    assert names == ["Test District Hospital", "Test Army Hospital", "Test Valley Clinic"]
    assert report.radius_km == 30.0 and len(rec.requests) == 1
    district = report.hospitals[0]
    assert (district.latitude, district.longitude, district.osm_id) == (34.165, 77.585, "way/101")
    assert district.phone == "+91 1982 000000"  # first of several numbers
    assert report.hospitals[2].phone is None  # "call reception" is not a phone number
    assert report.hospitals[2].name == "Test Valley Clinic"  # name:en fallback


def test_overpass_request_has_user_agent_and_bounded_query(make_http):
    rec, client = hospitals(make_http, load("overpass_hospitals"))
    run(client.get_hospitals(*LEH))
    request = rec.requests[0]
    assert request.headers["User-Agent"] == USER_AGENT
    query = request.url.params["data"]
    assert '"amenity"="hospital"' in query and "around:30000,34.1500,77.6000" in query
    assert query.startswith("[out:json][timeout:25]")


def test_overpass_widens_to_60_km_when_nothing_found(make_http):
    rec, client = hospitals(make_http, sequence(
        httpx.Response(200, json={"elements": []}), httpx.Response(200, json=load("overpass_hospitals"))
    ))
    report = run(client.get_hospitals(*LEH))
    queries = [r.url.params["data"] for r in rec.requests]
    assert "around:30000" in queries[0] and "around:60000" in queries[1]
    assert report.radius_km == 60.0 and report.hospitals


def test_overpass_nothing_within_60_km_is_an_empty_report(make_http):
    _, client = hospitals(make_http, {"elements": []})
    report = run(client.get_hospitals(*LEH))
    assert report.hospitals == [] and report.radius_km == 60.0


def test_overpass_server_runtime_error_is_unavailable(make_http):
    _, client = hospitals(make_http, {"elements": [], "remark": "runtime error: Query timed out"})
    with pytest.raises(ProviderUnavailableError, match="runtime error"):
        run(client.get_hospitals(*LEH))


def test_overpass_missing_elements_is_invalid(make_http):
    _, client = hospitals(make_http, {"version": 0.6})
    with pytest.raises(ProviderResponseError, match="elements"):
        run(client.get_hospitals(*LEH))


def test_overpass_retries_429_with_retry_after(make_http, fake_sleep):
    handler = sequence(httpx.Response(429, headers={"Retry-After": "2"}), httpx.Response(200, json=load("overpass_hospitals")))
    _, client = hospitals(make_http, handler)
    assert run(client.get_hospitals(*LEH)).hospitals
    assert fake_sleep.delays == [2.0]


def test_overpass_gateway_timeouts_give_up(make_http):
    _, client = hospitals(make_http, sequence(httpx.Response(504)))
    with pytest.raises(ProviderUnavailableError, match="HTTP 504 after 3 attempts"):
        run(client.get_hospitals(*LEH))


def test_build_query_and_distance():
    assert "around:60000,28.6000,77.2000" in build_query(28.6, 77.2, 60)
    assert distance_km(28.61, 77.21, 28.61, 77.21) == 0
    assert distance_km(28.6139, 77.2090, 34.1526, 77.5771) == pytest.approx(616, abs=5)  # Delhi -> Leh


# ---- Caching of the travel providers ----


class TravelFakeService:
    def __init__(self) -> None:
        self.calls: list[tuple[str, float, float]] = []
        self.fail = False

    async def fetch(self, provider, latitude, longitude):
        self.calls.append((provider, latitude, longitude))
        if self.fail:
            raise ProviderUnavailableError(provider, "timeout after 3 attempts")
        if provider == HIST:
            return ClimateNormals(years=[2025], days=[])
        return HospitalReport(hospitals=[], radius_km=60.0)


def cached_service():
    clock, store, service = FakeClock(NOW), FakeStore(), TravelFakeService()
    policy = CachePolicy(grid_degrees=0.05, ttls={}, max_stale=timedelta(hours=6))  # travel TTL defaults to 30 days
    return CachedEnvironmentService(service, store, policy, clock=clock), service, store, clock


def test_travel_providers_are_cached_per_cell_for_30_days():
    cached, service, store, clock = cached_service()
    first = run(cached.get_hospitals(34.16, 77.58))
    assert first.source.source == "live" and first.source.expires_at == NOW + timedelta(days=30)
    (key,) = store.rows
    assert key[0] == "hospitals" and str(key[1]) == "34.1500" and str(key[2]) == "77.6000"
    assert service.calls == [(OSM, 34.15, 77.6)]  # queried at the cell centre, not the stop
    clock.advance(days=29)
    assert run(cached.get_hospitals(34.16, 77.58)).source.source == "cache"
    assert len(service.calls) == 1
    normals = run(cached.get_climate_normals(34.16, 77.58))
    assert normals.source.source == "live" and isinstance(normals.value, ClimateNormals)
    assert {k[0] for k in store.rows} == {"hospitals", "climate"}


def test_travel_provider_failure_never_raises():
    cached, service, store, _ = cached_service()
    service.fail = True
    result = run(cached.get_hospitals(34.16, 77.58))
    assert result.value is None and result.failure.kind == "unavailable" and store.rows == {}
    store.fail_get = True
    result = run(cached.get_climate_normals(34.16, 77.58))
    assert result.value is None and "cache: read failed; fetching live" in result.warnings


def test_travel_payloads_round_trip():
    normals = ClimateNormals(years=[2025], days=[])
    assert decode(HIST, encode(HIST, normals)) == normals
    report = HospitalReport(hospitals=[], radius_km=30.0)
    assert decode(OSM, encode(OSM, report)) == report


def test_overpass_uses_its_own_longer_timeout_and_fewer_retries():
    from app.services.environment import EnvironmentService
    from app.services.environment.overpass import HTTP_TIMEOUT, MAX_ATTEMPTS
    from tests.unit.environment.test_service import settings

    seen = []

    def handler(request):
        if request.url.host == "overpass-api.de":  # the main server (mirrors are tried after it)
            seen.append(request.extensions["timeout"])
        return httpx.Response(502)

    async def go():
        async with EnvironmentService.create(settings=settings(), transport=httpx.MockTransport(handler), sleep=_no_sleep) as service:
            with pytest.raises(ProviderUnavailableError, match=f"after {MAX_ATTEMPTS} attempts"):
                await service.hospitals.get_hospitals(*LEH)

    run(go())
    assert len(seen) == MAX_ATTEMPTS and seen[0]["read"] == HTTP_TIMEOUT.read


async def _no_sleep(seconds):
    return None
