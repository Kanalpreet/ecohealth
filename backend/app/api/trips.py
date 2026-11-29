"""/trips: Travel Mode trip CRUD and the Trip Health Plan, scoped to the current user
(docs/travel.md).

Another user's trip returns 404, exactly like a missing one. Elevation per stop
comes from the cached elevation provider and never fails a request.
"""

import asyncio
import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated, Protocol

import anyio.from_thread
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.api.deps import CurrentUser, DbDep
from app.models import Trip, User
from app.schemas.trip import TripCreate, TripRead, TripSummary, TripUpdate
from app.schemas.trip_plan import TripPlan
from app.services import alerts, trips
from app.services.family import LimitReachedError, NotFoundError
from app.services.travel.alerts import travel_alert
from app.services.travel.models import TripInput, trip_input
from app.services.travel.plan import TravelEnvironment, make_plan
from app.services.trips import TripValidationError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/trips", tags=["trips"])

_TRIP_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trip not found")
ELEVATION_TIMEOUT_SECONDS = 8.0
TRAVEL_ALERT_TIMEOUT_SECONDS = 10.0


# ---- environment (optional: trips and plans work without it) ----


class ElevationProvider(Protocol):
    async def get_elevations(self, points: Sequence[tuple[float, float]]) -> list[float | None]: ...


def get_travel_environment(request: Request) -> TravelEnvironment | None:
    """The shared CachedEnvironmentService, or None if it isn't running."""
    return getattr(request.app.state, "environment", None)


TravelEnvDep = Annotated[TravelEnvironment | None, Depends(get_travel_environment)]


async def _fetch_elevations(provider: ElevationProvider, points: list[tuple[float, float]]) -> list[float | None]:
    return await asyncio.wait_for(provider.get_elevations(points), timeout=ELEVATION_TIMEOUT_SECONDS)


def elevations_for(provider: ElevationProvider | None, points: list[tuple[float, float]]) -> list[float | None]:
    """Called from sync endpoints (worker thread): runs the async provider on the event loop.
    Any failure (provider down, timeout, bug) gives None for every point."""
    if provider is None or not points:
        return [None] * len(points)
    try:
        values = anyio.from_thread.run(_fetch_elevations, provider, points)
        return list(values) if len(values) == len(points) else [None] * len(points)
    except Exception as exc:  # noqa: BLE001 - elevation is optional
        logger.warning("Elevation lookup failed: %s", type(exc).__name__)
        return [None] * len(points)


# ---- travel alert (never fails the trip request) ----


async def _alert_plan(environment: TravelEnvironment | None, data: TripInput):
    plan = make_plan(environment, data, datetime.now(UTC), include_hospitals=False)
    return await asyncio.wait_for(plan, timeout=TRAVEL_ALERT_TIMEOUT_SECONDS)


def maybe_create_travel_alert(db: DbDep, user: User, trip_id: uuid.UUID, environment: TravelEnvironment | None) -> None:
    """After a trip is created or its stops/travellers change: run the plan and, if any
    traveller's overall level is High or above, create ONE travel alert (deduplicated by
    trip and plan inputs). Any failure is logged (class name only) and swallowed."""
    try:
        data = trip_input(trips.get_trip(db, user, trip_id), user.timezone)
        spec = travel_alert(anyio.from_thread.run(_alert_plan, environment, data), data)
        if spec is not None:
            alerts.create_alert(
                db, user.id, alert_type="travel", level=spec.level, title=spec.title, body=spec.body,
                member_ids=spec.member_ids, trip_id=trip_id, dedupe_key=spec.dedupe_key,
            )
            db.commit()
    except Exception as exc:  # noqa: BLE001 - the trip itself is already saved
        db.rollback()
        logger.warning("Travel alert step failed: %s", type(exc).__name__)


# ---- helpers ----


def owned_trip(db: DbDep, user: User, trip_id: uuid.UUID) -> Trip:
    try:
        return trips.get_trip(db, user, trip_id)
    except NotFoundError:
        raise _TRIP_NOT_FOUND from None


def _unprocessable(exc: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))


# ---- endpoints ----


@router.get("", response_model=list[TripSummary])
def list_trips(user: CurrentUser, db: DbDep) -> list[TripSummary]:
    return [trips.to_summary(t) for t in trips.list_trips(db, user)]


@router.post("", response_model=TripRead, status_code=status.HTTP_201_CREATED)
def create_trip(body: TripCreate, user: CurrentUser, db: DbDep, elevation: TravelEnvDep) -> TripRead:
    try:
        trips.check_trip_limit(db, user)
        members = trips.owned_members(db, user, body.member_ids)
    except LimitReachedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except TripValidationError as exc:
        raise _unprocessable(exc) from None
    elevations = elevations_for(elevation, trips.stop_points(body.stops))
    trip = trips.create_trip(db, user, body, members, elevations)
    db.commit()
    trip_id = trip.id
    maybe_create_travel_alert(db, user, trip_id, elevation)
    return trips.to_read(trips.get_trip(db, user, trip_id))


@router.get("/{trip_id}", response_model=TripRead)
def read_trip(trip_id: uuid.UUID, user: CurrentUser, db: DbDep) -> TripRead:
    return trips.to_read(owned_trip(db, user, trip_id))


@router.patch("/{trip_id}", response_model=TripRead)
def update_trip(trip_id: uuid.UUID, body: TripUpdate, user: CurrentUser, db: DbDep, elevation: TravelEnvDep) -> TripRead:
    trip = owned_trip(db, user, trip_id)
    try:
        trips.check_update(trip, body)
        members = trips.owned_members(db, user, body.member_ids) if body.member_ids is not None else None
    except TripValidationError as exc:
        raise _unprocessable(exc) from None
    elevations = elevations_for(elevation, trips.stop_points(body.stops)) if body.stops is not None else None
    trips.update_trip(db, trip, body, members, elevations)
    db.commit()
    db.expire_all()
    if body.stops is not None or body.member_ids is not None:
        maybe_create_travel_alert(db, user, trip_id, elevation)
    return trips.to_read(trips.get_trip(db, user, trip_id))


@router.delete("/{trip_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_trip(trip_id: uuid.UUID, user: CurrentUser, db: DbDep) -> Response:
    db.delete(owned_trip(db, user, trip_id))  # stops and traveller links cascade
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def get_plan_input(trip_id: uuid.UUID, user: CurrentUser, db: DbDep) -> TripInput:
    """Sync dependency (thread pool): loads the owned trip as plain data. Not yours -> 404."""
    return trip_input(owned_trip(db, user, trip_id), user.timezone)


@router.get("/{trip_id}/plan", response_model=TripPlan)
async def trip_plan(data: Annotated[TripInput, Depends(get_plan_input)], environment: TravelEnvDep) -> TripPlan:
    """Trip Health Plan, computed on request from cached environment data (docs/travel.md).
    Provider failures never fail the plan: they are reported in it."""
    return await make_plan(environment, data, datetime.now(UTC))
