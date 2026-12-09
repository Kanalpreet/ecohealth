"""Request bodies for the Phase 3 chat, memory and calendar APIs (docs/api-contract-phase3.md)."""

import uuid
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ConversationCreate(_Input):
    title: str | None = Field(default=None, max_length=100)


class MessageCreate(_Input):
    content: str = Field(min_length=1, max_length=1000)


class MemoryCreate(_Input):
    member_id: uuid.UUID | None = None
    text: str = Field(min_length=3, max_length=200)
    # 'chat' when the user confirms one of the assistant's memory_suggestions, else 'user'.
    source: Literal["chat", "user"] = "user"


class CalendarEvent(_Input):
    title: str = Field(min_length=1, max_length=100)
    start: AwareDatetime
    end: AwareDatetime
    note: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def end_after_start(self) -> "CalendarEvent":
        if self.end <= self.start:
            raise ValueError("end must be after start")
        if (self.end - self.start).total_seconds() > 7 * 24 * 3600:
            raise ValueError("an event can last at most 7 days")
        return self
