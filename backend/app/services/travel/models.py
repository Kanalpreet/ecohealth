"""Plain inputs of the Trip Health Plan (built from ORM objects, no database access later)."""

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from app.services.environment.cache import CachedValue
from app.services.environment.models import EnvironmentSnapshot
from app.services.risk import MemberProfile


@dataclass(frozen=True)
class StopInput:
    position: int
    place: str
    lat: float
    lon: float
    elevation_m: float | None
    arrive_date: date
    leave_date: date

    @property
    def dates(self) -> list[date]:
        """Every calendar day spent at the stop (arrive..leave, inclusive)."""
        return [self.arrive_date + timedelta(days=i) for i in range((self.leave_date - self.arrive_date).days + 1)]


@dataclass(frozen=True)
class TravellerInput:
    member_id: uuid.UUID
    profile: MemberProfile
    relation: str | None = None  # pseudonym label for the AI ("Father"), never the name


@dataclass(frozen=True)
class TripInput:
    trip_id: uuid.UUID
    name: str
    trip_type: str
    start_date: date
    end_date: date
    timezone: str  # the user's IANA time zone: stop dates are local dates there
    stops: list[StopInput]  # travel order
    travellers: list[TravellerInput]


@dataclass
class StopEnvironment:
    """What the providers returned for one stop (any part may be missing)."""

    snapshot: EnvironmentSnapshot | None = None
    normals: CachedValue | None = None
    hospitals: CachedValue | None = None
    elevation_m: float | None = None  # the stop's elevation, filled from the provider if missing
    notes: list[str] = field(default_factory=list)


def trip_input(trip: Any, timezone: str) -> TripInput:
    """From a Trip ORM object (stops and members loaded)."""
    members = sorted(trip.members, key=lambda m: (m.created_at, m.id))
    return TripInput(
        trip_id=trip.id,
        name=trip.name,
        trip_type=trip.trip_type,
        start_date=trip.start_date,
        end_date=trip.end_date,
        timezone=timezone,
        stops=[
            StopInput(
                position=s.position, place=s.place, lat=float(s.lat), lon=float(s.lon),
                elevation_m=s.elevation_m, arrive_date=s.arrive_date, leave_date=s.leave_date,
            )
            for s in trip.stops
        ],
        travellers=[
            TravellerInput(member_id=m.id, profile=MemberProfile.model_validate(m), relation=getattr(m, "relation", None))
            for m in members
        ],
    )


@dataclass(frozen=True)
class StopConditions:
    """Summary of a stop's environment over the stay, used by warnings and the checklist."""

    position: int
    place: str
    elevation_m: float | None
    sleeps_here: bool
    max_c: float | None  # highest daily maximum (forecast hourly max or seasonal mean max)
    min_c: float | None  # lowest temperature (night minimum)
    max_uv: float | None  # forecast only
    max_aqi: float | None  # forecast only (CPCB AQI as used by the risk engine)
    estimate: bool  # temperatures come (at least partly) from the seasonal estimate
    mosquito_region: str | None
