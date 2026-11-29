"""Synthetic trips and provider results for Trip Health Plan unit tests (no network, no DB)."""

import uuid
from datetime import UTC, date, datetime, timedelta

from app.services.environment.cache import CachedValue
from app.services.environment.models import ClimateDay, ClimateNormals, Hospital, HospitalReport, ProviderSource
from app.services.risk import MemberProfile
from app.services.travel.models import StopInput, TravellerInput, TripInput

NOW = datetime(2026, 11, 29, 6, 0, tzinfo=UTC)  # 11:30 IST
D1 = date(2027, 6, 10)  # beyond the forecast horizon (seasonal estimate)

PAPA = TravellerInput(uuid.UUID(int=1), MemberProfile(name="Papa", age=68, conditions=["heart_disease"]))
PRIYA = TravellerInput(uuid.UUID(int=2), MemberProfile(name="Priya", age=34, conditions=["asthma"]))
HEALTHY = TravellerInput(uuid.UUID(int=3), MemberProfile(name="Ravi", age=30))
AARAV = TravellerInput(uuid.UUID(int=4), MemberProfile(name="Aarav", age=6))

DELHI = (28.61, 77.21, 216.0)
LEH = (34.16, 77.58, 3500.0)
PANGONG = (33.76, 78.66, 4225.0)
GOA = (15.5, 73.83, 7.0)


def stop(position: int, place: str, where: tuple[float, float, float | None], arrive: date, leave: date) -> StopInput:
    lat, lon, elevation = where
    return StopInput(position, place, lat, lon, elevation, arrive, leave)


def leh_trip(start: date = D1, travellers=(PAPA, PRIYA), pangong_day: int = 3) -> TripInput:
    """Delhi (day 0, no night) -> Leh -> Pangong Tso (arrive on day `pangong_day`, one night)."""
    end = start + timedelta(days=pangong_day + 1)
    stops = [
        stop(1, "Delhi", DELHI, start, start),
        stop(2, "Leh", LEH, start, start + timedelta(days=pangong_day)),
        stop(3, "Pangong Tso", PANGONG, start + timedelta(days=pangong_day), end),
    ]
    return TripInput(uuid.UUID(int=99), "Leh trip", "holiday", start, end, "Asia/Kolkata", stops, list(travellers))


def simple_trip(where, start: date = D1, nights: int = 3, travellers=(HEALTHY,), trip_type="holiday", place="Goa") -> TripInput:
    end = start + timedelta(days=nights)
    return TripInput(uuid.UUID(int=98), f"{place} trip", trip_type, start, end, "Asia/Kolkata",
                     [stop(1, place, where, start, end)], list(travellers))


def normals(min_c: float | None, max_c: float | None) -> CachedValue:
    days = [ClimateDay(month=m, day=d, min_c=min_c, max_c=max_c, precipitation_mm=1.0, years=5)
            for m in range(1, 13) for d in range(1, 32) if not (m == 2 and d > 29) and not (m in (4, 6, 9, 11) and d == 31)]
    return CachedValue(ClimateNormals(years=[2021, 2022, 2023, 2024, 2025], days=days),
                       ProviderSource(source="live", fetched_at=NOW))


def hospitals(*items: tuple[str, float, float]) -> CachedValue:
    report = HospitalReport(
        hospitals=[Hospital(name=n, latitude=lat, longitude=lon, osm_id=f"node/{i}") for i, (n, lat, lon) in enumerate(items)],
        radius_km=30.0,
    )
    return CachedValue(report, ProviderSource(source="cache", fetched_at=NOW))
