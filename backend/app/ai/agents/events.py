"""Trace events of an agent run: short, human-readable steps for the Activity Center.

Events never contain raw prompts, names, ids or coordinates: only member LABELS, place
names and short summaries. Labels are replaced by the owner's real member names only
when the events are served to that owner (app/services/agent_runs.py).

The sink (if any) persists each event as soon as it happens, so the SSE stream can show
the run live. It runs in a worker thread (it uses a synchronous database session).
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

import anyio.to_thread

logger = logging.getLogger(__name__)

EventType = Literal["plan", "tool_call", "tool_result", "handoff", "review", "revise", "final", "error"]
MAX_TITLE = 200
MAX_DETAIL = 1000

AGENT_NAMES: dict[str, str] = {
    "supervisor": "Supervisor",
    "environment": "Environment agent",
    "research": "Research agent",
    "activity_planner": "Activity Planner",
    "travel": "Travel agent",
    "writer": "Advisor",
    "assistant": "Assistant writer",  # Phase 3 chat
    "verifier": "Safety & Verification",
    "system": "EcoHealth",
}


@dataclass(frozen=True)
class TraceEvent:
    seq: int
    ts: datetime
    agent: str
    type: EventType
    title: str
    detail: str | None = None
    duration_ms: int | None = None


Sink = Callable[[TraceEvent], None]


class EventRecorder:
    def __init__(self, sink: Sink | None = None) -> None:
        self.sink = sink
        self.events: list[TraceEvent] = []

    async def emit(self, agent: str, type_: EventType, title: str, detail: str | None = None,
                   duration_ms: int | None = None) -> TraceEvent:
        name = AGENT_NAMES.get(agent, agent)
        full = title if title.startswith(name) else f"{name}: {title}"
        event = TraceEvent(
            seq=len(self.events) + 1, ts=datetime.now(UTC), agent=agent, type=type_, title=full[:MAX_TITLE],
            detail=detail[:MAX_DETAIL] if detail else None, duration_ms=duration_ms,
        )
        self.events.append(event)
        if self.sink is not None:
            try:
                await anyio.to_thread.run_sync(self.sink, event)
            except Exception as exc:  # noqa: BLE001 - tracing must never break the advice
                logger.warning("agent run: event not saved (%s)", type(exc).__name__)
        return event
