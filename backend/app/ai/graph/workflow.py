"""Build and run the advice StateGraph (LangGraph). See nodes.py for each step."""

import logging
from dataclasses import dataclass, field
from datetime import datetime

from langchain_core.callbacks import UsageMetadataCallbackHandler
from langgraph.graph import END, START, StateGraph

from app.ai import fallback_config as fcfg
from app.ai.graph import nodes
from app.ai.graph.state import AdviceDeps, AdviceState, HomeInputs, TripInputs
from app.ai.schemas import FamilyAdvice, TripAdvice
from app.ai.tracing import trace_config

logger = logging.getLogger(__name__)


@dataclass
class AdviceRun:
    advice: FamilyAdvice | TripAdvice
    model: str | None  # "provider/model" of the Advisor, None for template advice
    tokens: dict[str, int] = field(default_factory=dict)  # input / output / total over all agent calls
    revisions: int = 0
    error: str | None = None


def _go_on(next_node: str):
    def route(state: AdviceState) -> str:
        return "assemble" if state.get("fallback_note") else next_node

    return route


def _after_prepare(state: AdviceState) -> str:
    if state.get("unavailable") or state.get("fallback_note") or not state.get("people"):
        return "assemble"
    return "context_analyst"


def _after_review(state: AdviceState) -> str:
    if state.get("approved") or state.get("fallback_note"):
        return "assemble"
    return "advisor"  # revise (bounded by nodes.MAX_REVISIONS)


def build_advice_graph(deps: AdviceDeps):
    g = StateGraph(AdviceState)
    g.add_node("prepare", nodes.prepare)
    g.add_node("context_analyst", nodes.make_context_analyst(deps))
    g.add_node("health_knowledge", nodes.make_health_knowledge(deps))
    g.add_node("advisor", nodes.make_advisor(deps))
    g.add_node("safety_reviewer", nodes.make_safety_reviewer(deps))
    g.add_node("assemble", nodes.assemble)
    g.add_edge(START, "prepare")
    g.add_conditional_edges("prepare", _after_prepare, ["context_analyst", "assemble"])
    g.add_conditional_edges("context_analyst", _go_on("health_knowledge"), ["health_knowledge", "assemble"])
    g.add_conditional_edges("health_knowledge", _go_on("advisor"), ["advisor", "assemble"])
    g.add_conditional_edges("advisor", _go_on("safety_reviewer"), ["safety_reviewer", "assemble"])
    g.add_conditional_edges("safety_reviewer", _after_review, ["advisor", "assemble"])
    g.add_edge("assemble", END)
    return g.compile()


def _tokens(handler: UsageMetadataCallbackHandler) -> dict[str, int]:
    usage = handler.usage_metadata or {}
    totals = {"input": 0, "output": 0, "total": 0}
    for u in usage.values():
        totals["input"] += int(u.get("input_tokens", 0))
        totals["output"] += int(u.get("output_tokens", 0))
        totals["total"] += int(u.get("total_tokens", 0))
    return totals


async def run_advice(inputs: HomeInputs | TripInputs, deps: AdviceDeps, *, now: datetime) -> AdviceRun:
    """Run the graph. Never raises for AI problems: the result is then the template advice.

    Errors in the deterministic part (risk engine, trip plan) are real bugs and propagate.
    """
    kind = "home" if isinstance(inputs, HomeInputs) else "trip"
    now = now.replace(microsecond=0)  # "06:00:30.123456" would look like a precise coordinate to the privacy check
    state: AdviceState = {"kind": kind, "inputs": inputs, "now": now}
    if deps.models is None:
        state["fallback_note"] = deps.skip_note or fcfg.TEMPLATE_NOTE
    usage = UsageMetadataCallbackHandler()
    config = trace_config(run_name=f"advice_{kind}", extra_tags=[f"scope:{kind}"])
    config["callbacks"] = [*config.get("callbacks", []), usage]
    final = await build_advice_graph(deps).ainvoke(state, config=config)
    run = AdviceRun(
        advice=nodes.apply_names(final["result"], nodes.member_names(inputs)), model=final.get("model"), tokens=_tokens(usage),
        revisions=final.get("revisions", 0), error=final.get("error"),
    )
    logger.info(
        "advice run: scope=%s source=%s model=%s revisions=%d tokens in=%d out=%d total=%d%s",
        kind, run.advice.source, run.model or "-", run.revisions, run.tokens["input"], run.tokens["output"],
        run.tokens["total"], f" error={run.error}" if run.error else "",
    )
    return run
