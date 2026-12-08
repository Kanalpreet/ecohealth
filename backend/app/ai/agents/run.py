"""Run the Phase 2 agent graph once (daily or trip advice) and collect the outcome.

Never raises for AI problems: the advice is then the template (status "fallback").
Errors in the deterministic part (risk engine, trip plan, environment) propagate and
the caller marks the run "failed".
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime

from langchain_core.callbacks import UsageMetadataCallbackHandler

from app.ai.agents.events import EventRecorder
from app.ai.agents.graph import AgentState, RunDeps, build_agent_graph
from app.ai.graph.nodes import with_names
from app.ai.schemas import FamilyAdvice, TripAdvice
from app.ai.tracing import trace_config
from app.ai.tools.context import ToolContext

logger = logging.getLogger(__name__)
RECURSION_LIMIT = 60  # graph steps; real loops are bounded by the round / revision limits


@dataclass
class AgentRunOutcome:
    advice: FamilyAdvice | TripAdvice
    status: str  # done | fallback
    model: str | None
    plan: dict
    agents_used: list[str]
    tokens: dict[str, int] = field(default_factory=dict)
    error: str | None = None


def _tokens(handler: UsageMetadataCallbackHandler) -> dict[str, int]:
    totals = {"input": 0, "output": 0, "total": 0}
    for u in (handler.usage_metadata or {}).values():
        totals["input"] += int(u.get("input_tokens", 0))
        totals["output"] += int(u.get("output_tokens", 0))
        totals["total"] += int(u.get("total_tokens", 0))
    return totals


def label_names(ctx: ToolContext) -> dict[str, str]:
    """label -> the member's real name. Server-side only: used after the run, never in prompts."""
    return {label: m.name for label, m in ctx.members.items() if m.name}


def apply_names(advice: FamilyAdvice | TripAdvice, names: dict[str, str]) -> FamilyAdvice | TripAdvice:
    """Labels -> real names in every text of the advice and its explanation (`relation` keeps the label)."""
    def n(text: str) -> str:
        return with_names(text, names)

    cards = [c.model_copy(update={"actions": [n(a) for a in c.actions], "why": n(c.why), "dos": [n(a) for a in c.dos],
                                  "donts": [n(a) for a in c.donts]}) for c in advice.members]
    update: dict = {"summary": n(advice.summary), "members": cards}
    if advice.explanation is not None:
        ex = advice.explanation
        update["explanation"] = ex.model_copy(update={
            "evidence": [e.model_copy(update={"claim": n(e.claim)}) for e in ex.evidence],
            "uncertainty": [n(u) for u in ex.uncertainty],
        })
    return advice.model_copy(update=update)


async def run_agents(ctx: ToolContext, recorder: EventRecorder, models: dict | None, *,
                     skip_note: str | None = None) -> AgentRunOutcome:
    ctx.now = ctx.now.replace(microsecond=0)  # sub-second digits would look like coordinates to the privacy check
    deps = RunDeps(ctx=ctx, recorder=recorder, models=models, skip_note=skip_note)
    usage = UsageMetadataCallbackHandler()
    config = trace_config(run_name=f"agents_{ctx.kind}", extra_tags=[f"scope:{ctx.kind}", "phase:2"])
    config["callbacks"] = [*config.get("callbacks", []), usage]
    config["recursion_limit"] = RECURSION_LIMIT
    state: AgentState = {"kind": ctx.kind}
    final = await build_agent_graph(deps).ainvoke(state, config=config)
    advice = apply_names(final["result"], label_names(ctx))
    status = "done" if advice.source == "ai" else "fallback"
    outcome = AgentRunOutcome(
        advice=advice, status=status, model=final.get("model"), plan=final.get("plan") or {},
        agents_used=list(final.get("agents_used") or []), tokens=_tokens(usage), error=final.get("error"),
    )
    by_model = ", ".join(f"{m}={int(u.get('total_tokens', 0))}" for m, u in (usage.usage_metadata or {}).items())
    logger.info("agent run: kind=%s status=%s agents=%s tokens in=%d out=%d total=%d (%s)%s", ctx.kind, status,
                ",".join(outcome.agents_used) or "-", outcome.tokens["input"], outcome.tokens["output"],
                outcome.tokens["total"], by_model or "-", f" error={outcome.error}" if outcome.error else "")
    return outcome


def map_labels(text: str | None, names: dict[str, str]) -> str | None:
    """For trace events served to their owner: labels -> names."""
    if not text:
        return text
    for label in sorted(names, key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(label)}(?!\w)", names[label], text)
    return text
