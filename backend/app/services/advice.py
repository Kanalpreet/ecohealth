"""Advice service (go A3): cache per day, usage limits, run the graph, store the result.

Transaction ownership: these functions flush or commit where noted. The usage
reservation is committed BEFORE any LLM call (see app/ai/usage.py).
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.ai import fallback_config as fcfg
from app.ai.graph import AdviceDeps, AdviceRun
from app.ai.llm import AGENT_ROLES, ResilientChatModel, get_chat_model
from app.ai.schemas import FamilyAdvice, TripAdvice
from app.ai.usage import SqlUsageStore, UsageLimiter
from app.models import Advice, User

logger = logging.getLogger(__name__)

Scope = Literal["daily", "trip"]
REFRESH_LIMIT_PER_DAY = 3
NOTE_LIMIT = "Daily AI advice limit reached; showing standard advice."


class AdviceNotFound(Exception):
    pass


class RefreshLimitReached(Exception):
    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("refresh limit reached")
        self.retry_after_seconds = retry_after_seconds


@dataclass
class AIToolkit:
    """Where the agents' models and the knowledge search tool come from (tests swap it)."""

    model_for: Callable[[str], ResilientChatModel] = get_chat_model
    search_tool_factory: Callable[[], Any] | None = None
    retriever_factory: Callable[[], Any] | None = None  # Phase 2: hybrid knowledge search
    web_search_factory: Callable[[], Any] | None = None  # Phase 3: () -> web search function or None

    def web_search(self) -> Any:
        if self.web_search_factory is not None:
            return self.web_search_factory()
        from app.ai.tools.chat_tools import tavily_search

        return tavily_search()

    def retriever(self) -> Callable[[], Any]:
        if self.retriever_factory is not None:
            return self.retriever_factory
        from app.ai.knowledge.hybrid import get_hybrid_retriever

        return get_hybrid_retriever

    def search_tool(self) -> Any:
        if self.search_tool_factory is not None:
            return self.search_tool_factory()
        from app.ai.knowledge import build_search_tool

        return build_search_tool()


def local_today(user: User, now: datetime) -> date:
    return now.astimezone(ZoneInfo(user.timezone)).date()


def seconds_until_tomorrow(user: User, now: datetime) -> int:
    zone = ZoneInfo(user.timezone)
    local = now.astimezone(zone)
    midnight = datetime.combine(local.date() + timedelta(days=1), time.min, tzinfo=zone)
    return max(1, int((midnight - local).total_seconds()))


def get_row(db: Session, user: User, scope: Scope, for_date: date, trip_id: uuid.UUID | None = None) -> Advice | None:
    stmt = select(Advice).where(Advice.user_id == user.id, Advice.scope == scope, Advice.for_date == for_date)
    stmt = stmt.where(Advice.trip_id == trip_id) if trip_id else stmt.where(Advice.trip_id.is_(None))
    return db.execute(stmt).scalar_one_or_none()


def to_advice(row: Advice) -> FamilyAdvice | TripAdvice:
    model = TripAdvice if row.scope == "trip" else FamilyAdvice
    return model.model_validate({**row.content, "id": row.id, "run_id": row.run_id})


def check_refresh_allowed(db: Session, user: User, now: datetime) -> None:
    row = get_row(db, user, "daily", local_today(user, now))
    if row is not None and row.refresh_count >= REFRESH_LIMIT_PER_DAY:
        raise RefreshLimitReached(seconds_until_tomorrow(user, now))


def ai_deps(db: Session, user: User, toolkit: AIToolkit) -> AdviceDeps:
    """Reserve one AI run (committed) and build the agents, or say why it is template advice."""
    limiter = UsageLimiter(SqlUsageStore(db))
    decision = limiter.try_acquire(user.id)
    db.commit()  # the reservation is saved before any LLM call
    if not decision.allowed:
        note = NOTE_LIMIT if decision.reason in ("user_limit", "global_limit") else fcfg.TEMPLATE_NOTE
        return AdviceDeps(models=None, skip_note=note)
    try:
        # Phase 2: one model per agent role; the knowledge search is a tool of the Research agent.
        models = {role: toolkit.model_for(role) for role in AGENT_ROLES}
        return AdviceDeps(models=models)
    except Exception as exc:  # noqa: BLE001 - AIUnavailable (no provider) etc.: template, run given back
        logger.info("advice: AI not available (%s)", type(exc).__name__)
        limiter.store.decrement(user.id, limiter.clock().astimezone(UTC).date())
        db.commit()
        return AdviceDeps(models=None, skip_note=fcfg.TEMPLATE_NOTE)


def store(
    db: Session, user: User, scope: Scope, for_date: date, run: AdviceRun, *,
    trip_id: uuid.UUID | None = None, refresh: bool = False, run_id: uuid.UUID | None = None,
) -> FamilyAdvice | TripAdvice:
    """Insert or replace the advice of that day (and trip). Unavailable advice is not stored."""
    advice = run.advice
    if advice.status == "unavailable":
        return advice
    content = advice.model_dump(mode="json", exclude={"id"})
    values = {"user_id": user.id, "scope": scope, "trip_id": trip_id, "for_date": for_date, "content": content,
              "source": advice.source, "model": run.model, "refresh_count": 1 if refresh else 0, "run_id": run_id}
    stmt = insert(Advice).values(**values)
    if scope == "daily":
        target = {"index_elements": [Advice.user_id, Advice.for_date], "index_where": Advice.scope == "daily"}
    else:
        target = {"index_elements": [Advice.user_id, Advice.trip_id, Advice.for_date],
                  "index_where": (Advice.scope == "trip") & Advice.trip_id.is_not(None)}
    stmt = stmt.on_conflict_do_update(
        **target,
        set_={
            "content": stmt.excluded.content, "source": stmt.excluded.source, "model": stmt.excluded.model,
            "created_at": datetime.now(UTC), "useful": None, "feedback_at": None, "run_id": stmt.excluded.run_id,
            "refresh_count": Advice.refresh_count + (1 if refresh else 0),
        },
    ).returning(Advice.id)
    advice_id = db.execute(stmt).scalar_one()
    db.commit()
    return advice.model_copy(update={"id": advice_id})


def set_feedback(db: Session, user: User, advice_id: uuid.UUID, useful: bool) -> None:
    row = db.execute(select(Advice).where(Advice.id == advice_id, Advice.user_id == user.id)).scalar_one_or_none()
    if row is None:
        raise AdviceNotFound
    row.useful = useful
    row.feedback_at = datetime.now(UTC)
    db.commit()


def list_for_export(db: Session, user: User) -> list[Advice]:
    return list(db.execute(
        select(Advice).where(Advice.user_id == user.id).order_by(Advice.created_at.desc(), Advice.id)
    ).scalars())
