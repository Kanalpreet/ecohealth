"""Alerts and alert settings (docs/alerts.md).

Deletion cascades in PostgreSQL: user -> alerts and user -> user_alert_settings; a
deleted trip leaves its alerts with trip_id = NULL. member_ids is a plain UUID array
(no foreign key): ids of members deleted later simply stop matching anyone.
"""

import uuid
from datetime import datetime, time

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import (
    ALERT_ACTION_URL_MAX_LENGTH,
    ALERT_BODY_MAX_LENGTH,
    ALERT_DEDUPE_KEY_MAX_LENGTH,
    ALERT_LEVEL_MAX_LENGTH,
    ALERT_LEVELS,
    ALERT_TITLE_MAX_LENGTH,
    ALERT_TYPE_MAX_LENGTH,
    ALERT_TYPES,
)
from app.core.database import Base

_TYPES_SQL = ", ".join(f"'{t}'" for t in ALERT_TYPES)
_LEVELS_SQL = ", ".join(f"'{lv}'" for lv in ALERT_LEVELS)

DEFAULT_QUIET_START = time(22, 0)
DEFAULT_QUIET_END = time(6, 0)


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (
        CheckConstraint(f"type IN ({_TYPES_SQL})", name="type_valid"),
        CheckConstraint(f"level IN ({_LEVELS_SQL})", name="level_valid"),
        # feedback_at is set exactly when useful is set.
        CheckConstraint("(useful IS NULL) = (feedback_at IS NULL)", name="feedback_together"),
        # NULL dedupe keys never conflict (PostgreSQL treats NULLs as distinct).
        UniqueConstraint("user_id", "dedupe_key", name="uq_alerts_user_id_dedupe_key"),
        # Feed: newest first per user, keyset pagination on (created_at, id).
        Index("ix_alerts_user_id_created_at_id", "user_id", text("created_at DESC"), "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid()
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(ALERT_TYPE_MAX_LENGTH))
    level: Mapped[str] = mapped_column(String(ALERT_LEVEL_MAX_LENGTH))
    title: Mapped[str] = mapped_column(String(ALERT_TITLE_MAX_LENGTH))
    body: Mapped[str] = mapped_column(String(ALERT_BODY_MAX_LENGTH))
    member_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), server_default=text("'{}'::uuid[]"), default=list
    )
    trip_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("trips.id", ondelete="SET NULL"), index=True)
    dedupe_key: Mapped[str | None] = mapped_column(String(ALERT_DEDUPE_KEY_MAX_LENGTH))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    useful: Mapped[bool | None] = mapped_column(Boolean)
    feedback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Phase 4: where the app should open the alert (same-site path, e.g. "/dashboard").
    action_url: Mapped[str | None] = mapped_column(String(ALERT_ACTION_URL_MAX_LENGTH))
    # Phase 4: true when one AI-written, Safety-reviewed sentence was added (daily cap counts these).
    ai_written: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)

    def __repr__(self) -> str:
        return f"Alert(id={self.id!s}, type={self.type!r})"


class UserAlertSettings(Base):
    """One row per user; a missing row means the defaults."""

    __tablename__ = "user_alert_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    daily_brief_email: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    browser_push: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    # Local clock times in User.timezone (like routines).
    quiet_start: Mapped[time] = mapped_column(Time, server_default=text("'22:00'"), default=DEFAULT_QUIET_START)
    quiet_end: Mapped[time] = mapped_column(Time, server_default=text("'06:00'"), default=DEFAULT_QUIET_END)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    def __repr__(self) -> str:
        return "UserAlertSettings()"
