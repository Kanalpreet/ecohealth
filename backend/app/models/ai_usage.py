"""Daily AI run counter per user (usage limits, docs/ai.md).

One row per (UTC day, user). The global daily count is the SUM over a day. Holds no
content, only counts. Rows of a deleted user are removed with the user (CASCADE).
"""

import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AiUsageDaily(Base):
    __tablename__ = "ai_usage_daily"
    __table_args__ = (CheckConstraint("runs >= 0", name="runs_not_negative"),)

    day: Mapped[date] = mapped_column(Date, primary_key=True)  # UTC calendar day
    # Indexed on its own too: the PK starts with day, and the CASCADE delete filters by user_id.
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    runs: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    def __repr__(self) -> str:
        return f"AiUsageDaily(day={self.day!s})"
