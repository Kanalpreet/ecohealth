"""Stored advice (go A3): one row per user per day (daily) or per trip per day (trip).

content is the advice object of docs/api-contract-advice.md (FamilyAdvice / TripAdvice)
as JSON. Deleting the user deletes their advice (CASCADE); deleting a trip keeps its
advice with trip_id = NULL. refresh_count counts POST /advice/today/refresh per day.
"""

import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Advice(Base):
    __tablename__ = "advice"
    __table_args__ = (
        CheckConstraint("scope IN ('daily', 'trip')", name="scope_valid"),
        CheckConstraint("source IN ('ai', 'template')", name="source_valid"),
        CheckConstraint("scope = 'trip' OR trip_id IS NULL", name="daily_has_no_trip"),
        CheckConstraint("(useful IS NULL) = (feedback_at IS NULL)", name="feedback_together"),
        CheckConstraint("refresh_count >= 0", name="refresh_count_not_negative"),
        # One per (user, scope, for_date, trip). Two partial indexes because trip_id is NULL
        # for daily advice (and after a trip is deleted, those rows must never conflict).
        Index("uq_advice_daily", "user_id", "for_date", unique=True, postgresql_where=text("scope = 'daily'")),
        Index("uq_advice_trip", "user_id", "trip_id", "for_date", unique=True,
              postgresql_where=text("scope = 'trip' AND trip_id IS NOT NULL")),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid()
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    scope: Mapped[str] = mapped_column(String(8))
    trip_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("trips.id", ondelete="SET NULL"), index=True)
    for_date: Mapped[date] = mapped_column(Date)  # the user's local date
    content: Mapped[dict] = mapped_column(JSONB)
    source: Mapped[str] = mapped_column(String(8))
    model: Mapped[str | None] = mapped_column(String(120))
    refresh_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    useful: Mapped[bool | None] = mapped_column(Boolean)
    feedback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Phase 2: the agent run that produced it (NULL for advice from before Phase 2).
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"), index=True)

    def __repr__(self) -> str:
        return f"Advice(id={self.id!s}, scope={self.scope!r})"
