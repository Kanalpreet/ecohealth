"""Alert and alert-settings API schemas (docs/alerts.md, docs/api-contract-trips-alerts.md)."""

import uuid
from typing import Annotated, Self

from pydantic import AwareDatetime, BaseModel, StrictBool, StringConstraints, model_validator

from app.core.constants import AlertLevel, AlertType
from app.schemas.common import InputSchema, ReadSchema, reject_explicit_nulls

# "HH:MM", 24-hour local clock time in User.timezone (what <input type="time"> sends).
ClockTime = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


class AlertRead(ReadSchema):
    id: uuid.UUID
    created_at: AwareDatetime
    type: AlertType
    level: AlertLevel
    title: str
    body: str
    member_ids: list[uuid.UUID]
    # additions to the contract
    trip_id: uuid.UUID | None
    useful: bool | None
    action_url: str | None = None  # Phase 4


class AlertPage(BaseModel):
    items: list[AlertRead]
    next_cursor: str | None  # null at the end


class AlertFeedback(InputSchema):
    useful: StrictBool  # true/false only (no "yes", 1, ...)


class AlertSettingsRead(BaseModel):
    daily_brief_email: bool
    browser_push: bool
    quiet_start: str  # "HH:MM"
    quiet_end: str


class AlertSettingsUpdate(InputSchema):
    """Partial update: omitted fields stay unchanged."""

    daily_brief_email: StrictBool | None = None
    browser_push: StrictBool | None = None
    quiet_start: ClockTime | None = None
    quiet_end: ClockTime | None = None

    @model_validator(mode="after")
    def no_nulls(self) -> Self:
        reject_explicit_nulls(self, ("daily_brief_email", "browser_push", "quiet_start", "quiet_end"))
        return self


class AlertExport(AlertRead):
    feedback_at: AwareDatetime | None
