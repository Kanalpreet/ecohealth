"""ToolContext: the owner-scoped data every agent tool works on.

It is built in code BEFORE the agents start, only from the signed-in user's own records
(their members, routines, home location, the trip they own). A tool can therefore never
reach another user's data: the LLM passes only labels ("Member 1"), a stop position or a
search query, and the tool resolves them inside this context. An unknown label or stop
is an error message to the model, never a database lookup.

Tool results are artifacts for our code too (measurements, safe hours, passages), so
the advice and its explanation are built from what the tools really returned.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from app.ai.context import PseudonymMap
from app.ai.graph.state import MemberInput
from app.ai.knowledge.retrieval import KnowledgeResult
from app.services.environment.models import EnvironmentSnapshot
from app.services.travel.models import TripInput

RunKind = Literal["daily", "trip"]


@dataclass
class ToolContext:
    kind: RunKind
    now: datetime
    timezone: str
    pmap: PseudonymMap
    members: dict[str, MemberInput]  # label -> the owner's member (labels only reach the LLM)
    environment: Any  # CachedEnvironmentService (or a fake); None = no environment service
    home: tuple[float, float] | None = None  # daily only; never sent to an LLM
    trip: TripInput | None = None
    area: str = "your home area"
    retriever_factory: Any = None  # () -> HybridRetriever
    # ---- caches and artifacts (filled by the tools) ----
    snapshots: dict[str, EnvironmentSnapshot] = field(default_factory=dict)  # "home" / "stop:2"
    plan: Any = None  # TripPlan
    measurements: dict[str, dict] = field(default_factory=dict)  # place -> current conditions
    forecast_checked: set[str] = field(default_factory=set)
    risk: dict[str, dict] = field(default_factory=dict)  # label -> calculate_risk result
    profiles: set[str] = field(default_factory=set)
    safe_hours: dict[str, dict] = field(default_factory=dict)  # label -> find_safe_hours result
    hospitals: dict[str, dict] = field(default_factory=dict)  # place -> summary
    passages: dict[str, KnowledgeResult] = field(default_factory=dict)  # card id -> passage
    searches: int = 0
