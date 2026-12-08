"""Inputs, dependencies and the shared state of the advice graph."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, TypedDict

from app.ai.context import LLMContext, PseudonymMap
from app.ai.knowledge.retrieval import KnowledgeResult
from app.ai.llm import ResilientChatModel
from app.ai.schemas import AdviceDraft, FamilyAdvice, TripAdvice
from app.services.environment.models import EnvironmentSnapshot
from app.services.risk import RoutineInput
from app.services.travel.models import TripInput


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
class HomeInputs:
    members: list[MemberInput]
    snapshot: EnvironmentSnapshot
    timezone: str
    area_name: str | None = None
    account_name: str | None = None
    secrets: list[Any] = field(default_factory=list)  # user id, email, home coordinates: checked, never sent


@dataclass
class TripInputs:
    trip: TripInput
    environment: Any  # TravelEnvironment | None (the plan works without it)
    account_name: str | None = None
    secrets: list[Any] = field(default_factory=list)


@dataclass
class AdviceDeps:
    """What the graph needs from outside. models=None -> template advice only (skip_note says why)."""

    models: dict[str, ResilientChatModel] | None
    search_tool: Any = None  # the A2 search_health_knowledge StructuredTool
    skip_note: str | None = None


class Person(TypedDict):
    label: str
    age_group: str
    conditions: list[str]
    level: str | None
    score: int | None
    top_factors: list[str]


class AdviceState(TypedDict, total=False):
    kind: Literal["home", "trip"]
    inputs: HomeInputs | TripInputs
    now: datetime
    # prepare (code)
    context: LLMContext
    pmap: PseudonymMap
    people: list[Person]
    template: FamilyAdvice | TripAdvice
    unavailable: bool
    # agents
    situation: dict[str, str]  # label -> summary
    passages: list[KnowledgeResult]
    passage_labels: dict[str, list[str]]  # label -> source ids retrieved for that label
    draft: AdviceDraft
    draft_model: str
    review_problems: list[str]
    revisions: int
    approved: bool
    # outcome
    fallback_note: str | None
    error: str | None
    result: FamilyAdvice | TripAdvice
    model: str | None
