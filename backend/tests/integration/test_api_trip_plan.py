"""GET /trips/{id}/plan against Supabase (rolled back) with mocked providers (no network)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.services.environment.cache import CachedValue
from app.services.environment.models import (
    ClimateDay,
    ClimateNormals,
    Hospital,
    HospitalReport,
    ProviderFailure,
    ProviderSource,
)
from app.services.risk.risk_config import LEVEL_ORDER
from tests.integration.conftest import new_user

pytestmark = pytest.mark.integration

PAPA = {"name": "Papa", "age": 68, "conditions": ["heart_disease"]}
PRIYA = {"name": "Priya", "age": 34, "conditions": ["asthma"]}
# Synthetic coordinates -> elevation (m)
ELEVATIONS = {(28.61, 77.21): 216.0, (34.16, 77.58): 3500.0, (33.76, 78.66): 4225.0}


def _normals(min_c: float, max_c: float) -> ClimateNormals:
    days = [ClimateDay(month=m, day=d, min_c=min_c, max_c=max_c, precipitation_mm=0.5, years=5)
            for m in range(1, 13) for d in range(1, 29)]
    return ClimateNormals(years=[2021, 2022, 2023, 2024, 2025], days=days)


class FakeTravelEnvironment:
    """Stands in for CachedEnvironmentService in Travel Mode."""

    def __init__(self) -> None:
        self.fail = False
        self.calls: list[str] = []

    def _source(self) -> ProviderSource:
        return ProviderSource(source="cache", fetched_at=datetime.now(UTC))

    async def get_elevations(self, points):
        self.calls.append("elevations")
        if self.fail:
            raise ConnectionError("down")
        return [ELEVATIONS.get((round(lat, 2), round(lon, 2))) for lat, lon in points]

    async def get_snapshot(self, latitude, longitude):
        self.calls.append("snapshot")
        raise ConnectionError("not used: trips in these tests are beyond the forecast horizon")

    async def get_climate_normals(self, latitude, longitude):
        self.calls.append("normals")
        if self.fail:
            return CachedValue(failure=ProviderFailure(provider="open-meteo-historical", kind="unavailable", reason="timeout"))
        cold = latitude > 30  # Ladakh: cold nights
        return CachedValue(_normals(-4.0, 18.0) if cold else _normals(27.0, 38.0), self._source())

    async def get_hospitals(self, latitude, longitude):
        self.calls.append("hospitals")
        if self.fail:
            raise TimeoutError
        report = HospitalReport(
            hospitals=[Hospital(name=f"Test Hospital {latitude:.2f}", latitude=latitude + 0.01, longitude=longitude,
                                phone="+91 0000 000000", osm_id=f"node/{int(latitude * 100)}")],
            radius_km=30.0,
        )
        return CachedValue(report, self._source())


@pytest.fixture
def travel_env(client):
    from app.api.trips import get_travel_environment
    from main import app

    fake = FakeTravelEnvironment()
    app.dependency_overrides[get_travel_environment] = lambda: fake
    return fake


def leh_trip_body(member_ids, start=None):
    start = start or (datetime.now(UTC).date() + timedelta(days=40))  # beyond the 5-day forecast

    def d(n):
        return (start + timedelta(days=n)).isoformat()

    return {
        "name": "Leh trip",
        "trip_type": "holiday",
        "start_date": d(0),
        "end_date": d(4),
        "member_ids": member_ids,
        "stops": [
            {"place": "Delhi", "lat": 28.61, "lon": 77.21, "arrive_date": d(0), "leave_date": d(0)},
            {"place": "Leh", "lat": 34.16, "lon": 77.58, "arrive_date": d(0), "leave_date": d(3)},
            {"place": "Pangong Tso", "lat": 33.76, "lon": 78.66, "arrive_date": d(3), "leave_date": d(4)},
        ],
    }


@pytest.fixture
def leh_trip(client, travel_env):
    _, h = new_user(client)
    papa = client.post("/members", headers=h, json=PAPA).json()["id"]
    priya = client.post("/members", headers=h, json=PRIYA).json()["id"]
    r = client.post("/trips", headers=h, json=leh_trip_body([papa, priya]))
    assert r.status_code == 201, r.text
    return h, r.json(), papa, priya


def test_plan_for_delhi_leh_pangong(client, leh_trip):
    h, trip, papa, priya = leh_trip
    assert [s["elevation_m"] for s in trip["stops"]] == [216.0, 3500.0, 4225.0]
    r = client.get(f"/trips/{trip['id']}/plan", headers=h)
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["trip_id"] == trip["id"] and plan["disclaimer"] and plan["generated_at"]
    travellers = {t["member_id"]: t for t in plan["travellers"]}
    assert LEVEL_ORDER.index(travellers[papa]["level"]) >= LEVEL_ORDER.index("High")
    assert any(w.startswith("Papa: a doctor's check-up is recommended") for w in plan["warnings"])
    inhaler = next(i for i in plan["checklist_details"] if i["item"] == "Inhaler and a spare")
    assert inhaler["member_ids"] == [priya] and "Inhaler and a spare" in plan["packing_checklist"]
    assert "Rest 48 hours in Leh before going higher." in plan["acclimatisation_notes"]
    assert len(plan["hospitals"]) == 3 and plan["hospitals"][0]["phone"] == "+91 0000 000000"
    assert [s["altitude_gain_m"] for s in plan["stops"]] == [None, 3284.0, 725.0]
    assert all(s["data_basis"] == "seasonal_estimate" for s in plan["stops"])
    assert plan["stops"][1]["air_quality"]["status"] == "not_available_yet"
    assert plan["altitude"]["risk_category"] == "high"
    assert plan["plan_version"] and plan["engine_version"]


def test_plan_of_another_users_trip_is_404(client, leh_trip):
    _, trip, _, _ = leh_trip
    _, other = new_user(client)
    assert client.get(f"/trips/{trip['id']}/plan", headers=other).status_code == 404
    assert client.get("/trips/00000000-0000-0000-0000-000000000000/plan", headers=other).status_code == 404


def test_plan_requires_authentication(client, leh_trip):
    _, trip, _, _ = leh_trip
    assert client.get(f"/trips/{trip['id']}/plan").status_code == 401


def test_provider_failures_degrade_gracefully(client, leh_trip, travel_env):
    h, trip, papa, _ = leh_trip
    travel_env.fail = True
    r = client.get(f"/trips/{trip['id']}/plan", headers=h)
    assert r.status_code == 200
    plan = r.json()
    assert plan["data_basis"] == "unavailable" and plan["hospitals"] == []
    assert len(plan["hospital_notes"]) == 3
    assert any("based on altitude only" in n for n in plan["notes"])
    papa_plan = next(t for t in plan["travellers"] if t["member_id"] == papa)
    assert papa_plan["level_basis"] == "altitude_only" and LEVEL_ORDER.index(papa_plan["level"]) >= LEVEL_ORDER.index("High")
    assert plan["acclimatisation_notes"] and plan["packing_checklist"] and plan["warnings"]


def test_plan_without_environment_service(client, leh_trip):
    from app.api.trips import get_travel_environment
    from main import app

    h, trip, _, _ = leh_trip
    app.dependency_overrides[get_travel_environment] = lambda: None
    r = client.get(f"/trips/{trip['id']}/plan", headers=h)
    assert r.status_code == 200 and r.json()["data_basis"] == "unavailable"


def test_plan_never_contains_secrets(client, leh_trip):
    h, trip, _, _ = leh_trip
    text = client.get(f"/trips/{trip['id']}/plan", headers=h).text
    assert "password" not in text and "argon2" not in text and "user_id" not in text
