"""Plain data types shared by the advice and chat agent runs (app/ai/agents, app/services)."""

import uuid
from dataclasses import dataclass, field
from typing import Any, TypedDict

from app.ai.llm import ResilientChatModel
from app.ai.schemas import FamilyAdvice, TripAdvice
from app.services.risk import RoutineInput


@dataclass(frozen=True)
class MemberInput:
    """Plain member data (no ORM object crosses into the async graph)."""

    id: uuid.UUID
    name: str | None
    age: int | None
    conditions: list[str]
    sensitivity: float = 1.0
    routines: list[RoutineInput] = field(default_factory=list)
    relation: str | None = None  # pseudonym label source ("Father"); never the name

    @classmethod
    def from_orm(cls, member: Any) -> "MemberInput":
        return cls(
            id=member.id, name=member.name, age=member.age, conditions=list(member.conditions or []),
            sensitivity=float(member.sensitivity), relation=getattr(member, "relation", None),
            routines=[RoutineInput.model_validate(r) for r in (getattr(member, "routines", None) or [])],
        )


@dataclass
class AdviceDeps:
    """What an advice run needs from outside. models=None -> template advice only (skip_note says why)."""

    models: dict[str, ResilientChatModel] | None
    search_tool: Any = None  # the A2 search_health_knowledge StructuredTool
    skip_note: str | None = None


@dataclass
class AdviceRun:
    """One finished advice run, as stored by app.services.advice.store()."""

    advice: FamilyAdvice | TripAdvice
    model: str | None  # "provider/model" of the Advisor, None for template advice
    tokens: dict[str, int] = field(default_factory=dict)  # input / output / total over all agent calls
    revisions: int = 0
    error: str | None = None


class Person(TypedDict):
    label: str
    age_group: str
    conditions: list[str]
    level: str | None
    score: int | None
    top_factors: list[str]
