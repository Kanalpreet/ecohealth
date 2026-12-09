"""Agent runs and their trace events (Phase 2, docs/api-contract-phase2.md).

One agent_runs row per advice generation or chat reply (kind 'chat', Phase 3); agent_run_events holds the
short, human-readable steps (plan, tool calls, handoffs, reviews). Events use member
LABELS ("Member 1"); `labels` maps label -> member id so the API can show real names to
the owner. Deleting the user deletes their runs and events (CASCADE). Events older than
30 days are removed by the SQL function cleanup_agent_run_events().
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

EVENT_TYPES = ("plan", "tool_call", "tool_result", "handoff", "review", "revise", "final", "error")


class AgentRun(Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        CheckConstraint("kind IN ('daily', 'trip', 'chat')", name="kind_valid"),
        CheckConstraint("status IN ('running', 'done', 'fallback', 'failed')", name="status_valid"),
        CheckConstraint("kind = 'trip' OR trip_id IS NULL", name="daily_has_no_trip"),
        CheckConstraint("tokens_total >= 0", name="tokens_not_negative"),
        Index("ix_agent_runs_user_started", "user_id", "started_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid())
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(8))
    trip_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("trips.id", ondelete="SET NULL"), index=True)
    status: Mapped[str] = mapped_column(String(10), default="running", server_default=text("'running'"))
    plan: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    agents_used: Mapped[list[str]] = mapped_column(ARRAY(String(30)), default=list, server_default=text("'{}'"))
    labels: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    tokens_total: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    def __repr__(self) -> str:
        return f"AgentRun(id={self.id!s}, kind={self.kind!r}, status={self.status!r})"


class AgentRunEvent(Base):
    __tablename__ = "agent_run_events"
    __table_args__ = (
        CheckConstraint("type IN (" + ", ".join(f"'{t}'" for t in EVENT_TYPES) + ")", name="type_valid"),
        CheckConstraint("seq >= 1", name="seq_positive"),
    )

    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    agent: Mapped[str] = mapped_column(String(30))
    type: Mapped[str] = mapped_column(String(12))
    title: Mapped[str] = mapped_column(String(200))
    detail: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
