"""Advice API bodies (the advice objects themselves are app.ai.schemas.FamilyAdvice / TripAdvice)."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict


class AdviceFeedback(BaseModel):
    useful: bool


class AdviceExport(BaseModel):
    """One stored advice in GET /me/export."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    scope: str
    trip_id: uuid.UUID | None
    for_date: date
    source: str
    model: str | None
    created_at: datetime
    useful: bool | None
    feedback_at: datetime | None
    content: dict
