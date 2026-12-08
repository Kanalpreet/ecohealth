"""Advice API (go A3, Phase 2 agents), see docs/api-contract-advice.md and api-contract-phase2.md.

Owner-scoped: another user's advice or trip returns 404. AI problems are never errors:
the response is then the template advice. Endpoints are sync (DB in the thread pool);
advice that is not cached yet is generated now by the Phase 2 agent graph (an agent run
is recorded, see app/services/agent_runs.py).
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.ai.schemas import FamilyAdvice, TripAdvice
from app.api.deps import CurrentUser, DbDep
from app.api.risk import EnvironmentDep, HomeDep
from app.api.trips import TravelEnvDep, owned_trip
from app.models import User
from app.schemas.advice import AdviceFeedback
from app.services import advice as service
from app.services import agent_runs, family

router = APIRouter(tags=["advice"])

NO_MEMBERS = "You have no family members yet. Add one with POST /members to get advice."


def get_ai_toolkit() -> service.AIToolkit:
    return service.AIToolkit()


ToolkitDep = Annotated[service.AIToolkit, Depends(get_ai_toolkit)]


def generate(db, user: User, kind: str, environment, toolkit, *, trip_id: uuid.UUID | None = None,
             refresh: bool = False) -> FamilyAdvice | TripAdvice:
    """Create an agent run and execute it now (in this worker thread), sharing the request session."""
    run = agent_runs.create_run(db, user, kind, trip_id)
    request = agent_runs.RunRequest(run_id=run.id, user_id=user.id, kind=kind, trip_id=trip_id,
                                    environment=environment, toolkit=toolkit, refresh=refresh)
    return agent_runs.execute_run(request, agent_runs.shared_session_factory(db), raise_errors=True)


def _generate_today(db, user: User, home, environment, toolkit, *, refresh: bool) -> FamilyAdvice:
    if not family.list_members(db, user):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NO_MEMBERS)
    return generate(db, user, "daily", environment, toolkit, refresh=refresh)


@router.get("/advice/today", response_model=FamilyAdvice)
def advice_today(user: CurrentUser, db: DbDep, home: HomeDep, environment: EnvironmentDep,
                 toolkit: ToolkitDep) -> FamilyAdvice:
    """Today's advice: the cached one, or generated now (and cached)."""
    if not family.list_members(db, user):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NO_MEMBERS)
    row = service.get_row(db, user, "daily", service.local_today(user, datetime.now(UTC)))
    if row is not None:
        return service.to_advice(row)
    return _generate_today(db, user, home, environment, toolkit, refresh=False)


@router.post("/advice/today/refresh", response_model=FamilyAdvice)
def refresh_advice_today(user: CurrentUser, db: DbDep, home: HomeDep, environment: EnvironmentDep,
                         toolkit: ToolkitDep) -> FamilyAdvice:
    """Regenerate today's advice (at most REFRESH_LIMIT_PER_DAY times per local day)."""
    try:
        service.check_refresh_allowed(db, user, datetime.now(UTC))
    except service.RefreshLimitReached as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Advice can be refreshed {service.REFRESH_LIMIT_PER_DAY} times per day. Try again tomorrow.",
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from None
    return _generate_today(db, user, home, environment, toolkit, refresh=True)


@router.get("/trips/{trip_id}/advice", response_model=TripAdvice)
def trip_advice(trip_id: uuid.UUID, user: CurrentUser, db: DbDep, environment: TravelEnvDep,
                toolkit: ToolkitDep) -> TripAdvice:
    """Advice for one trip, built on the Trip Health Plan (cached per trip per day)."""
    trip = owned_trip(db, user, trip_id)
    now = datetime.now(UTC)
    today = service.local_today(user, now)
    row = service.get_row(db, user, "trip", today, trip.id)
    if row is not None:
        return service.to_advice(row)
    return generate(db, user, "trip", environment, toolkit, trip_id=trip.id)


@router.post("/advice/{advice_id}/feedback", status_code=status.HTTP_204_NO_CONTENT)
def advice_feedback(advice_id: uuid.UUID, body: AdviceFeedback, user: CurrentUser, db: DbDep) -> Response:
    try:
        service.set_feedback(db, user, advice_id, body.useful)
    except service.AdviceNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Advice not found") from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
