"""User-approved memory (Phase 3): short preferences, routines and habits.

Examples: "walks at 6 AM", "prefers indoor exercise". Health conditions stay in the
member profile, not here. The assistant may only SUGGEST memory; a row is created when
the user confirms it (source 'chat') or types it (source 'user'). Max 50 per user (code).
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class UserMemory(Base):
    __tablename__ = "user_memory"
    __table_args__ = (
        CheckConstraint("source IN ('chat', 'user')", name="source_valid"),
        CheckConstraint("char_length(btrim(text)) >= 3", name="text_not_blank"),
        Index("ix_user_memory_user_created", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid())
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    member_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("family_members.id", ondelete="CASCADE"), index=True)
    text: Mapped[str] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(4))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
