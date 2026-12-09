"""Agent runs (Phase 2): create a run, execute the agent graph, save its trace events live,
store the advice with its run_id, and serve runs to their owner.

Transactions: execute_run() owns its session (it commits the run row, the usage
reservation and the advice). Trace events are written by a sink with their own short
session from the SessionFactory, so the SSE stream sees them while the run is going.

Privacy: events and runs hold member LABELS only. `labels` (label -> member id) lets
run_view() show the owner's real member names; names never go into prompts or events.
"""

import functools
import logging
import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import anyio.from_thread
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.ai.agents import EventRecorder, TraceEvent, run_agents
from app.ai.agents.run import map_labels
from app.ai.context import build_pseudonyms
from app.ai.graph import AdviceRun, MemberInput
from app.ai.schemas import FamilyAdvice, TripAdvice
from app.ai.tools import ToolContext
from app.core.database import SessionLocal, get_engine
from app.models import AgentRun, AgentRunEvent, FamilyMember, User
from app.services import advice as advice_service
from app.services import family, trips
from app.services.travel.models import trip_input

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], AbstractContextManager[Session]]
ACTIVE_RUN_MINUTES = 10  # a "running" run older than this is treated as stuck (not reused)
MAX_LIST = 50


class RunNotFound(Exception):
    pass


@contextmanager
def _new_session() -> Iterator[Session]:
    db = SessionLocal(bind=get_engine())
    try:
        yield db
    finally:
        db.close()


def new_session_factory() -> SessionFactory:
    """Real sessions (background runs, the SSE stream)."""
    return _new_session


def shared_session_factory(db: Session) -> SessionFactory:
    """Reuse one session (synchronous endpoints, tests, the demo). It is not closed here."""
    @contextmanager
    def factory() -> Iterator[Session]:
        yield db

    return factory


# ---------------------------------------------------------------------------
# create / find
# ---------------------------------------------------------------------------


def create_run(db: Session, user: User, kind: str, trip_id: uuid.UUID | None = None) -> AgentRun:
    """Insert a 'running' run (committed). Also removes trace events older than 30 days."""
    db.execute(text("SELECT public.cleanup_agent_run_events()"))
    run = AgentRun(user_id=user.id, kind=kind, trip_id=trip_id, status="running")
    db.add(run)
    db.commit()
    return run


def active_run(db: Session, user: User, kind: str, trip_id: uuid.UUID | None = None) -> AgentRun | None:
    """A run of the same kind still going (started in the last ACTIVE_RUN_MINUTES): reuse it."""
    since = datetime.now(UTC) - timedelta(minutes=ACTIVE_RUN_MINUTES)
    stmt = select(AgentRun).where(AgentRun.user_id == user.id, AgentRun.kind == kind, AgentRun.status == "running",
                                  AgentRun.started_at >= since)
    stmt = stmt.where(AgentRun.trip_id == trip_id) if trip_id else stmt.where(AgentRun.trip_id.is_(None))
    return db.execute(stmt.order_by(AgentRun.started_at.desc()).limit(1)).scalar_one_or_none()


def get_run(db: Session, user: User, run_id: uuid.UUID) -> AgentRun:
    run = db.execute(select(AgentRun).where(AgentRun.id == run_id, AgentRun.user_id == user.id)).scalar_one_or_none()
    if run is None:  # another user's run is "not found" too
        raise RunNotFound
    return run


def list_runs(db: Session, user: User, limit: int) -> list[AgentRun]:
    limit = max(1, min(limit, MAX_LIST))
    stmt = select(AgentRun).where(AgentRun.user_id == user.id).order_by(AgentRun.started_at.desc()).limit(limit)
    return list(db.execute(stmt).scalars())


def events_after(db: Session, run_id: uuid.UUID, seq: int) -> list[AgentRunEvent]:
    stmt = select(AgentRunEvent).where(AgentRunEvent.run_id == run_id, AgentRunEvent.seq > seq)
    return list(db.execute(stmt.order_by(AgentRunEvent.seq)).scalars())


# ---------------------------------------------------------------------------
# serving (labels -> the owner's member names)
# ---------------------------------------------------------------------------


def label_names(db: Session, user: User, run: AgentRun) -> dict[str, str]:
    ids = {}
    for label, mid in (run.labels or {}).items():
        try:
            ids[uuid.UUID(mid)] = label
        except (TypeError, ValueError):
            continue
    if not ids:
        return {}
    rows = db.execute(select(FamilyMember.id, FamilyMember.name)
                      .where(FamilyMember.user_id == user.id, FamilyMember.id.in_(ids))).all()
    return {ids[mid]: name for mid, name in rows if name}


def event_view(event: AgentRunEvent, names: dict[str, str]) -> dict[str, Any]:
    return {"seq": event.seq, "ts": event.ts, "agent": event.agent, "type": event.type,
            "title": map_labels(event.title, names), "detail": map_labels(event.detail, names),
            "duration_ms": event.duration_ms}


def _plan_view(plan: dict, names: dict[str, str]) -> dict:
    if not plan:
        return {}
    return {**({"intent": plan["intent"]} if plan.get("intent") else {}),
            "reasoning": map_labels(plan.get("reasoning"), names),
            "steps": [{"agent": s.get("agent"), "why": map_labels(s.get("why"), names)} for s in plan.get("steps", [])]}


def run_summary(run: AgentRun, names: dict[str, str]) -> dict[str, Any]:
    return {"id": run.id, "kind": run.kind, "trip_id": run.trip_id, "status": run.status,
            "plan": _plan_view(run.plan, names), "agents_used": list(run.agents_used or []),
            "tokens_total": run.tokens_total, "started_at": run.started_at, "finished_at": run.finished_at}


def run_view(db: Session, user: User, run: AgentRun) -> dict[str, Any]:
    names = label_names(db, user, run)
    return {**run_summary(run, names), "events": [event_view(e, names) for e in events_after(db, run.id, 0)]}


# ---------------------------------------------------------------------------
# execute
# ---------------------------------------------------------------------------


def _secrets(user: User) -> list:
    return [user.id, user.email, user.home_lat, user.home_lon]


def build_context(db: Session, user: User, kind: str, trip_id: uuid.UUID | None, environment: Any,
                  now: datetime, retriever_factory: Callable[[], Any]) -> ToolContext:
    """Everything the tools may use, loaded only from this user's own records."""
    trip = None
    if kind == "trip":
        trip = trip_input(trips.get_trip(db, user, trip_id), user.timezone)  # owner-scoped (NotFoundError)
        members = [MemberInput(id=t.member_id, name=t.profile.name, age=t.profile.age,
                               conditions=list(t.profile.conditions), sensitivity=t.profile.sensitivity,
                               relation=t.relation) for t in trip.travellers]
        home = None
    else:
        members = [MemberInput.from_orm(m) for m in family.list_members(db, user, with_routines=True)]
        home = (float(user.home_lat), float(user.home_lon)) if user.home_lat is not None else None
    pmap = build_pseudonyms(members, other_names=[user.name] if user.name else [], other_secrets=_secrets(user))
    by_label = {pmap.label(m.id): m for m in members}
    return ToolContext(kind=kind, now=now, timezone=user.timezone, pmap=pmap, members=by_label,
                       environment=environment, home=home, trip=trip, retriever_factory=retriever_factory)


def event_sink(sessions: SessionFactory, run_id: uuid.UUID) -> Callable[[TraceEvent], None]:
    def write(event: TraceEvent) -> None:
        with sessions() as db:
            db.add(AgentRunEvent(run_id=run_id, seq=event.seq, ts=event.ts, agent=event.agent, type=event.type,
                                 title=event.title, detail=event.detail, duration_ms=event.duration_ms))
            db.commit()

    return write


@dataclass
class RunRequest:
    run_id: uuid.UUID
    user_id: uuid.UUID
    kind: str  # daily | trip
    trip_id: uuid.UUID | None
    environment: Any
    toolkit: advice_service.AIToolkit
    refresh: bool = False


def execute_run(req: RunRequest, sessions: SessionFactory, *, raise_errors: bool = False
                ) -> FamilyAdvice | TripAdvice | None:
    """Run the agents for one run row and store the advice. Call from a worker thread
    (a sync endpoint or a background task): the async graph runs on the event loop."""
    with sessions() as db:
        run = db.get(AgentRun, req.run_id)
        user = db.get(User, req.user_id)
        if run is None or user is None or run.user_id != user.id:
            return None
        now = datetime.now(UTC)
        recorder = EventRecorder(sink=event_sink(sessions, run.id))
        try:
            ctx = build_context(db, user, req.kind, req.trip_id, req.environment, now, req.toolkit.retriever())
            run.labels = {label: str(m.id) for label, m in ctx.members.items()}
            db.commit()
            deps = advice_service.ai_deps(db, user, req.toolkit)  # reserves one AI run (committed)
            outcome = anyio.from_thread.run(functools.partial(
                run_agents, ctx, recorder, deps.models, skip_note=deps.skip_note))
            advice = outcome.advice.model_copy(update={"run_id": run.id})
            scope = "daily" if req.kind == "daily" else "trip"
            stored = advice_service.store(db, user, scope, advice_service.local_today(user, now),
                                          AdviceRun(advice=advice, model=outcome.model), trip_id=req.trip_id,
                                          refresh=req.refresh, run_id=run.id)
            run = db.get(AgentRun, req.run_id)
            run.status = outcome.status
            run.plan = outcome.plan
            run.agents_used = outcome.agents_used
            run.tokens_total = outcome.tokens.get("total", 0)
            run.finished_at = datetime.now(UTC)
            db.commit()
            return stored
        except Exception as exc:
            logger.warning("agent run %s failed (%s)", req.run_id, type(exc).__name__)
            try:
                db.rollback()
            except Exception:  # noqa: BLE001 - e.g. the connection is gone
                pass
            _mark_failed(req.run_id, sessions, recorder)
            if raise_errors:
                raise
            return None


def _mark_failed(run_id: uuid.UUID, sessions: SessionFactory, recorder: EventRecorder) -> None:
    """Best effort: an error event and status 'failed' (through a fresh session where possible)."""
    try:
        anyio.from_thread.run(recorder.emit, "system", "error", "the run failed", "internal error")
        with sessions() as db:
            failed = db.get(AgentRun, run_id)
            if failed is not None:
                failed.status = "failed"
                failed.finished_at = datetime.now(UTC)
                db.commit()
    except Exception as exc:  # noqa: BLE001 - never mask the original error
        logger.warning("agent run %s: could not mark it failed (%s)", run_id, type(exc).__name__)

