"""AI usage limits: a per-user and a global cap on LLM runs per UTC day.

One "run" is one advice generation (every agent call inside it counts as one run).
Over a limit the caller shows the template advice: it is never an error for the user.

The check reserves first and gives back on refusal (increment -> compare -> decrement),
so two concurrent requests can never both pass the last free slot.

Transaction ownership: SqlUsageStore only flushes. The caller commits, and should
commit the reservation BEFORE calling the LLM so a crash cannot hide the usage.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Literal, Protocol

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.ai_usage import AiUsageDaily

DenyReason = Literal["ok", "ai_disabled", "user_limit", "global_limit"]


@dataclass(frozen=True)
class UsageDecision:
    allowed: bool
    reason: DenyReason
    user_runs: int  # runs counted today for this user (after this decision)
    global_runs: int
    user_limit: int
    global_limit: int


class UsageStore(Protocol):
    def increment(self, user_id: uuid.UUID, day: date) -> tuple[int, int]:
        """Add one run; return (user runs, global runs) for the day after adding."""

    def decrement(self, user_id: uuid.UUID, day: date) -> None: ...

    def counts(self, user_id: uuid.UUID, day: date) -> tuple[int, int]: ...


class InMemoryUsageStore:
    """For unit tests and local tools (not shared between processes)."""

    def __init__(self) -> None:
        self.runs: dict[tuple[date, uuid.UUID], int] = {}

    def _global(self, day: date) -> int:
        return sum(n for (d, _), n in self.runs.items() if d == day)

    def increment(self, user_id: uuid.UUID, day: date) -> tuple[int, int]:
        self.runs[(day, user_id)] = self.runs.get((day, user_id), 0) + 1
        return self.runs[(day, user_id)], self._global(day)

    def decrement(self, user_id: uuid.UUID, day: date) -> None:
        if self.runs.get((day, user_id), 0) > 0:
            self.runs[(day, user_id)] -= 1

    def counts(self, user_id: uuid.UUID, day: date) -> tuple[int, int]:
        return self.runs.get((day, user_id), 0), self._global(day)


class SqlUsageStore:
    """ai_usage_daily table. Atomic upsert, so concurrent requests count correctly."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def _global(self, day: date) -> int:
        return self.session.scalar(select(func.coalesce(func.sum(AiUsageDaily.runs), 0)).where(AiUsageDaily.day == day))

    def increment(self, user_id: uuid.UUID, day: date) -> tuple[int, int]:
        stmt = (
            insert(AiUsageDaily)
            .values(day=day, user_id=user_id, runs=1)
            .on_conflict_do_update(
                index_elements=[AiUsageDaily.day, AiUsageDaily.user_id], set_={"runs": AiUsageDaily.runs + 1}
            )
            .returning(AiUsageDaily.runs)
        )
        user_runs = self.session.execute(stmt).scalar_one()
        return user_runs, self._global(day)

    def decrement(self, user_id: uuid.UUID, day: date) -> None:
        self.session.execute(
            update(AiUsageDaily)
            .where(AiUsageDaily.day == day, AiUsageDaily.user_id == user_id, AiUsageDaily.runs > 0)
            .values(runs=AiUsageDaily.runs - 1)
        )

    def counts(self, user_id: uuid.UUID, day: date) -> tuple[int, int]:
        user_runs = self.session.scalar(
            select(AiUsageDaily.runs).where(AiUsageDaily.day == day, AiUsageDaily.user_id == user_id)
        )
        return user_runs or 0, self._global(day)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class UsageLimiter:
    def __init__(
        self, store: UsageStore, settings: Settings | None = None, clock: Callable[[], datetime] = _utc_now
    ) -> None:
        self.store = store
        self.settings = settings or get_settings()
        self.clock = clock

    def _day(self) -> date:
        return self.clock().astimezone(UTC).date()

    def _decision(self, allowed: bool, reason: DenyReason, user_runs: int, global_runs: int) -> UsageDecision:
        return UsageDecision(
            allowed, reason, user_runs, global_runs,
            self.settings.ai_user_daily_run_limit, self.settings.ai_global_daily_run_limit,
        )

    def try_acquire(self, user_id: uuid.UUID) -> UsageDecision:
        """Reserve one run for this user today, or refuse (caller shows template advice)."""
        day = self._day()
        if not self.settings.ai_enabled:
            return self._decision(False, "ai_disabled", *self.store.counts(user_id, day))
        user_runs, global_runs = self.store.increment(user_id, day)
        if user_runs > self.settings.ai_user_daily_run_limit:
            self.store.decrement(user_id, day)
            return self._decision(False, "user_limit", user_runs - 1, global_runs - 1)
        if global_runs > self.settings.ai_global_daily_run_limit:
            self.store.decrement(user_id, day)
            return self._decision(False, "global_limit", user_runs - 1, global_runs - 1)
        return self._decision(True, "ok", user_runs, global_runs)

    def remaining(self, user_id: uuid.UUID) -> int:
        """Runs this user can still start today (the smaller of both limits)."""
        user_runs, global_runs = self.store.counts(user_id, self._day())
        return max(0, min(self.settings.ai_user_daily_run_limit - user_runs, self.settings.ai_global_daily_run_limit - global_runs))
