"""Travel alert: ONE alert per trip and plan inputs when any traveller's overall level is
High or above (docs/alerts.md). Pure functions; creation goes through
app.services.alerts.create_alert()."""

from dataclasses import dataclass

from app.core.constants import ALERT_TITLE_MAX_LENGTH
from app.schemas.trip_plan import TripPlan
from app.services.alerts import hashed_key
from app.services.risk import factors as fx
from app.services.travel.models import TripInput

ALERT_FROM_LEVEL = "High"  # alert when a traveller's overall level is High or above
BODY = "See the Trip Health Plan for altitude advice, warnings and the packing list."


@dataclass(frozen=True)
class TravelAlertSpec:
    level: str
    title: str
    body: str
    member_ids: list
    dedupe_key: str


def plan_inputs_key(trip: TripInput) -> str:
    """Same trip + same plan inputs -> same key, so the alert is created only once.
    Inputs: dates, stops (place-independent: coordinates, elevation, dates) and each
    traveller's id, age, conditions and sensitivity."""
    payload = {
        "dates": [trip.start_date.isoformat(), trip.end_date.isoformat()],
        "stops": [[s.position, s.lat, s.lon, s.elevation_m, s.arrive_date.isoformat(), s.leave_date.isoformat()]
                  for s in trip.stops],
        "travellers": [[str(t.member_id), t.profile.age, sorted(t.profile.conditions), t.profile.sensitivity]
                       for t in trip.travellers],
    }
    return hashed_key(f"travel:{trip.trip_id}", payload)


def _names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def travel_alert(plan: TripPlan, trip: TripInput) -> TravelAlertSpec | None:
    threshold = fx.level_index(ALERT_FROM_LEVEL)
    high = [t for t in plan.travellers if t.level is not None and fx.level_index(t.level) >= threshold]
    if not high:
        return None
    worst = max((t.level for t in high), key=fx.level_index)
    title = f"{trip.name}: {worst} risk for {_names([t.name or 'a traveller' for t in high])}"
    if len(title) > ALERT_TITLE_MAX_LENGTH:
        title = title[: ALERT_TITLE_MAX_LENGTH - 1].rstrip() + "…"
    return TravelAlertSpec(
        level=worst, title=title, body=BODY, member_ids=[t.member_id for t in high], dedupe_key=plan_inputs_key(trip)
    )
