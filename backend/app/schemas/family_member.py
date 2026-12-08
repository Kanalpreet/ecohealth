"""Family member API schemas. user_id is never accepted from clients."""

import uuid
from typing import Annotated, Self

from pydantic import (
    AwareDatetime,
    BeforeValidator,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.core.constants import (
    HEALTH_NOTES_MAX_LENGTH,
    MAX_CONDITION_SUGGESTIONS,
    AGE_MAX,
    AGE_MIN,
    CONDITION_CODE_MAX_LENGTH,
    CONDITION_CODE_PATTERN,
    MAX_CONDITIONS,
    SENSITIVITY_DEFAULT,
    SENSITIVITY_MAX,
    SENSITIVITY_MIN,
)
from pydantic import BaseModel

from app.core.constants import Relation
from app.schemas.common import InputSchema, Name, NotBool, ReadSchema, dedupe, reject_explicit_nulls


def _normalise_code(value: object) -> object:
    # Runs BEFORE the pattern check (StringConstraints' to_lower would run after it).
    return value.strip().lower() if isinstance(value, str) else value


ConditionCode = Annotated[
    str,
    BeforeValidator(_normalise_code),
    StringConstraints(min_length=1, max_length=CONDITION_CODE_MAX_LENGTH, pattern=CONDITION_CODE_PATTERN),
]
Age = Annotated[int, NotBool, Field(ge=AGE_MIN, le=AGE_MAX)]
Sensitivity = Annotated[float, NotBool, Field(ge=SENSITIVITY_MIN, le=SENSITIVITY_MAX)]
Conditions = Annotated[list[ConditionCode], Field(max_length=MAX_CONDITIONS)]
HealthNotes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=HEALTH_NOTES_MAX_LENGTH)]


def _not_self(value: str | None) -> str | None:
    # The self member is created by registration only; it cannot be added or re-assigned.
    if value == "self":
        raise ValueError('relation "self" is reserved for your own profile')
    return value


class FamilyMemberCreate(InputSchema):
    name: Name
    age: Age
    relation: Relation = "other"
    conditions: Conditions = Field(default_factory=list)
    sensitivity: Sensitivity = SENSITIVITY_DEFAULT
    health_notes: HealthNotes | None = None

    _dedupe = field_validator("conditions")(dedupe)
    # relation "self" is allowed here only when the user has no self member yet (409 otherwise).


class FamilyMemberUpdate(InputSchema):
    name: Name | None = None
    age: Age | None = None
    relation: Relation | None = None
    conditions: Conditions | None = None
    sensitivity: Sensitivity | None = None
    health_notes: HealthNotes | None = None  # null or "" clears the notes (and the suggestions)

    _relation = field_validator("relation")(_not_self)

    @field_validator("conditions")
    @classmethod
    def dedupe_conditions(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else dedupe(value)

    @model_validator(mode="after")
    def no_nulls(self) -> Self:
        reject_explicit_nulls(self, ("name", "age", "relation", "conditions", "sensitivity"))
        return self


class ConditionSuggestion(BaseModel):
    code: str
    label: str
    reason: str


class FamilyMemberRead(ReadSchema):
    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    age: int | None  # None only for your own profile until you add your age
    relation: str
    is_self: bool
    conditions: list[str]
    sensitivity: float
    health_notes: str | None
    condition_suggestions: list[ConditionSuggestion]

    @model_validator(mode="before")
    @classmethod
    def unsaved_defaults(cls, data: object) -> object:
        # An unsaved ORM object has no column defaults yet; use the database defaults.
        if not isinstance(data, dict):
            data = {name: getattr(data, name, None) for name in cls.model_fields}
        defaults = {"relation": "other", "is_self": False, "condition_suggestions": []}
        return {**data, **{k: v for k, v in defaults.items() if data.get(k) is None}}
    created_at: AwareDatetime
    updated_at: AwareDatetime


class AcceptSuggestions(InputSchema):
    codes: Annotated[list[ConditionCode], Field(min_length=1, max_length=MAX_CONDITION_SUGGESTIONS)]

    _dedupe = field_validator("codes")(dedupe)
