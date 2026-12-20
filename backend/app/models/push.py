"""Browser web push subscriptions (Phase 4, docs/api-contract-phase4.md).

One row per browser endpoint. The endpoint is unique: subscribing the same browser again
moves it to the current user. Deleting a user deletes their subscriptions (CASCADE).
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

PUSH_ENDPOINT_MAX_LENGTH = 1000
PUSH_P256DH_MAX_LENGTH = 200
PUSH_AUTH_MAX_LENGTH = 100


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"
    __table_args__ = (CheckConstraint("endpoint LIKE 'https://%'", name="endpoint_https"),)

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid()
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    endpoint: Mapped[str] = mapped_column(String(PUSH_ENDPOINT_MAX_LENGTH), unique=True)
    p256dh: Mapped[str] = mapped_column(String(PUSH_P256DH_MAX_LENGTH))
    auth: Mapped[str] = mapped_column(String(PUSH_AUTH_MAX_LENGTH))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    def __repr__(self) -> str:  # never the endpoint (it works like a secret address)
        return f"PushSubscription(id={self.id!s})"
