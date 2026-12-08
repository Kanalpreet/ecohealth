"""Family member model (sensitive: health-related data)."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.ext.mutable import MutableList
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import (
    AGE_MAX,
    AGE_MIN,
    CONDITION_CODE_MAX_LENGTH,
    HEALTH_NOTES_MAX_LENGTH,
    NAME_MAX_LENGTH,
    RELATION_MAX_LENGTH,
    RELATIONS,
    SENSITIVITY_DEFAULT,
    SENSITIVITY_MAX,
    SENSITIVITY_MIN,
)
from app.core.database import Base

if TYPE_CHECKING:
    from app.models.routine import Routine
    from app.models.user import User


class FamilyMember(Base):
    __tablename__ = "family_members"
    __table_args__ = (
        CheckConstraint(f"age BETWEEN {AGE_MIN} AND {AGE_MAX}", name="age_range"),
        CheckConstraint(
            f"sensitivity BETWEEN {SENSITIVITY_MIN} AND {SENSITIVITY_MAX}", name="sensitivity_range"
        ),
        CheckConstraint(
            "relation IN (" + ", ".join(f"'{r}'" for r in RELATIONS) + ")", name="relation_valid"
        ),
        # The self member and relation "self" always go together.
        CheckConstraint("is_self = (relation = 'self')", name="self_relation_consistent"),
        # Exactly one self member per user (at most one here; registration creates it).
        Index("uq_family_members_one_self", "user_id", unique=True, postgresql_where=text("is_self")),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid()
    )
    # Indexed: every ownership query filters by user_id. CASCADE: a member's
    # data has no meaning (and must not linger) once the account is deleted.
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(NAME_MAX_LENGTH))
    # NULL only for a self member created without an age (registration / data migration).
    age: Mapped[int | None] = mapped_column(Integer)
    relation: Mapped[str] = mapped_column(
        String(RELATION_MAX_LENGTH), default="other", server_default=text("'other'")
    )
    is_self: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    # Optional free text from the user (max 300). Sent to the LLM only pseudonymised.
    health_notes: Mapped[str | None] = mapped_column(String(HEALTH_NOTES_MAX_LENGTH))
    # [{code, label, reason}] from the LLM, limited to known condition codes; the user accepts them.
    condition_suggestions: Mapped[list[dict]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    # MutableList: without it, in-place edits like .append() are silently not saved.
    conditions: Mapped[list[str]] = mapped_column(
        MutableList.as_mutable(ARRAY(String(CONDITION_CODE_MAX_LENGTH))),
        default=list,
        server_default=text("'{}'"),
    )
    sensitivity: Mapped[float] = mapped_column(
        Float, default=SENSITIVITY_DEFAULT, server_default=text(str(SENSITIVITY_DEFAULT))
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    user: Mapped["User"] = relationship(back_populates="family_members")
    routines: Mapped[list["Routine"]] = relationship(
        back_populates="member",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    def __repr__(self) -> str:  # id only: no name, age or health data
        return f"FamilyMember(id={self.id!s})"
