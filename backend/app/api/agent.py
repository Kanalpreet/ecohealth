"""Agent API (Phase 2), see docs/api-contract-phase2.md.

Advice is generated in the background by the Supervisor + specialist agents; the client
follows the run live over Server-Sent Events. Owner-scoped: another user's run or trip
returns 404. Member labels in the trace are shown as the owner's real member names.
"""

import json
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, StreamingResponse

from app.api.advice import NO_MEMBERS, ToolkitDep
from app.api.deps import CurrentUser, DbDep
from app.api.risk import EnvironmentDep, HomeDep
from app.api.trips import TravelEnvDep, owned_trip
from app.models import User
from app.services import advice as advice_service
from app.services import agent_runs, family

router = APIRouter(prefix="/agent", tags=["agent"])

RUN_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
STREAM_POLL_SECONDS = 0.5
STREAM_MAX_SECONDS = 300  # then "done" with the current status


def get_session_factory() -> agent_runs.SessionFactory:
    """Sessions for background runs and the stream (the demo overrides this)."""
    return agent_runs.new_session_factory()


SessionsDep = Annotated[agent_runs.SessionFactory, Depends(get_session_factory)]


def _start(db, user: User, kind: str, trip_id: uuid.UUID | None, environment, toolkit, sessions,
           background: BackgroundTasks) -> JSONResponse:
    today = advice_service.local_today(user, datetime.now(UTC))
    row = advice_service.get_row(db, user, kind, today, trip_id)
    if row is not None:
        return JSONResponse({"run_id": str(row.run_id) if row.run_id else None, "cached": True})
    run = agent_runs.active_run(db, user, kind, trip_id)
    if run is None:
        run = agent_runs.create_run(db, user, kind, trip_id)
        request = agent_runs.RunRequest(run_id=run.id, user_id=user.id, kind=kind, trip_id=trip_id,
                                        environment=environment, toolkit=toolkit)
        background.add_task(agent_runs.execute_run, request, sessions)
    return JSONResponse({"run_id": str(run.id), "cached": False}, status_code=status.HTTP_202_ACCEPTED)


@router.post("/advice/today", status_code=status.HTTP_202_ACCEPTED)
def start_daily_advice(user: CurrentUser, db: DbDep, home: HomeDep, environment: EnvironmentDep,
                       toolkit: ToolkitDep, sessions: SessionsDep, background: BackgroundTasks) -> JSONResponse:
    """Start today's advice run (202 {run_id}), or point to today's cached advice ({run_id, cached: true})."""
    if not family.list_members(db, user):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NO_MEMBERS)
    return _start(db, user, "daily", None, environment, toolkit, sessions, background)


@router.post("/trips/{trip_id}/advice", status_code=status.HTTP_202_ACCEPTED)
def start_trip_advice(trip_id: uuid.UUID, user: CurrentUser, db: DbDep, environment: TravelEnvDep,
                      toolkit: ToolkitDep, sessions: SessionsDep, background: BackgroundTasks) -> JSONResponse:
    trip = owned_trip(db, user, trip_id)
    return _start(db, user, "trip", trip.id, environment, toolkit, sessions, background)


@router.get("/runs")
def list_runs(user: CurrentUser, db: DbDep, limit: Annotated[int, Query(ge=1, le=agent_runs.MAX_LIST)] = 20
              ) -> list[dict[str, Any]]:
    """Latest runs first (for the Activity Center), without their events."""
    return [agent_runs.run_summary(r, agent_runs.label_names(db, user, r))
            for r in agent_runs.list_runs(db, user, limit)]


@router.get("/runs/{run_id}")
def read_run(run_id: uuid.UUID, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    try:
        run = agent_runs.get_run(db, user, run_id)
    except agent_runs.RunNotFound:
        raise RUN_NOT_FOUND from None
    return agent_runs.run_view(db, user, run)


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(jsonable_encoder(data), ensure_ascii=False)}\n\n"


@router.get("/runs/{run_id}/stream")
def stream_run(run_id: uuid.UUID, user: CurrentUser, db: DbDep, sessions: SessionsDep) -> StreamingResponse:
    """Server-Sent Events: one "event" message per trace event, then "done" {status}."""
    try:
        agent_runs.get_run(db, user, run_id)  # 404 before streaming starts
    except agent_runs.RunNotFound:
        raise RUN_NOT_FOUND from None
    user_id = user.id

    def events() -> Iterator[str]:
        last, started = 0, time.monotonic()
        while True:
            with sessions() as s:
                owner = s.get(User, user_id)
                run = agent_runs.get_run(s, owner, run_id)
                s.refresh(run)
                names = agent_runs.label_names(s, owner, run)
                new = agent_runs.events_after(s, run_id, last)
                status_now = run.status
                views = [agent_runs.event_view(e, names) for e in new]
            for view in views:
                last = view["seq"]
                yield _sse("event", view)
            if status_now != "running" or time.monotonic() - started > STREAM_MAX_SECONDS:
                yield _sse("done", {"status": status_now})
                return
            if not views:
                time.sleep(STREAM_POLL_SECONDS)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
