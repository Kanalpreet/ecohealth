"""Phase 3 chat: one user message -> one agent run with the SAME Supervisor, specialists and tools.

    gate (code: emergency words -> fixed "call 112" reply, no agents)
      -> prepare (code: risk engine levels, as in Phase 2)
      -> chat_supervisor (LLM 20b: web_search tool call only for news intent, then intent + at most
                          3 specialists)
      -> dispatch <-> environment | activity_planner | research | travel   (Phase 2 nodes)
      -> assistant (LLM 20b: 2-6 sentences from tool results + passages only; retry after the
                    Retry-After wait, then a shorter answer, before falling back)
      -> verifier (deterministic safety filter + LLM 20b; max 1 revision for chat)
      -> finish (code: labels -> names, sources, web sources, calendar and memory suggestions)

Token limits per chat answer (target ~10k): at most 3 specialists, at most 5 agent-chosen
tool calls, find_safe_hours only for the member asked about, short tool results (no hourly
arrays), the last 4 messages. web_search is offered only when code finds news intent (GRAP,
warnings, closures), and web links are attached only when the writer marks them as used.

Out-of-scope questions get a fixed polite redirect without extra agents. Any failure gives
a safe template reply built from the risk engine (run status "fallback"); an "error" trace
event says which agent failed and why. The LLM only ever
sees labels, the pseudonymised question, the last messages and the approved memory.
"""

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Literal
from zoneinfo import ZoneInfo

from langchain_core.callbacks import UsageMetadataCallbackHandler
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from app.ai import fallback_config as fcfg
from app.ai.agents import prompts
from app.ai.agents.chat_checks import draft_problems as chat_draft_problems
from app.ai.agents.events import AGENT_NAMES, EventRecorder
from app.ai.agents.explain import fill_safe_hours
from app.ai.agents.graph import (
    REVIEW_PASSAGE_CHARS,
    SPECIALISTS,
    WRITER_PASSAGE_CHARS,
    AgentState,
    PlanStep,
    RunDeps,
    Verdict,
    _best_hours,
    _measurements,
    _messages,
    _people_brief,
    _run_tool,
    _task,
    _with,
    dispatch,
    make_prepare,
    make_specialist,
)
from app.ai.context import APPROVED_CONDITIONS
from app.ai.errors import AIUnavailable
from app.ai.graph.nodes import with_names
from app.ai.llm import ainvoke_structured
from app.ai.safety import check_percentages, check_text
from app.ai.tools import TOOLS, ToolContext
from app.ai.tools.registry import MAX_PASSAGES_TOTAL
from app.ai.tracing import trace_config

logger = logging.getLogger(__name__)

Intent = Literal["current_risk", "best_time", "why_risk_high", "trip_question", "health_guidance", "out_of_scope"]
MAX_CHAT_REVISIONS = 1
RECURSION_LIMIT = 50
MAX_ANSWER_SENTENCES = 6
SHORT_ANSWER_SENTENCES = 3
MAX_SPECIALISTS = 3
MAX_TOOL_CALLS = 5
HISTORY_MESSAGES = 4
# Writer retries: on these failures wait (Retry-After, else this) and try again, then shorter.
WRITER_RETRY_KINDS = ("rate_limit", "json_validate_failed", "invalid_output", "timeout", "server")
WRITER_DEFAULT_WAIT_SECONDS = 3.0
WRITER_MAX_WAIT_SECONDS = 20.0

# News intent (decided in code, not by the LLM): only then is web_search offered.
NEWS_PATTERN = re.compile(
    r"\b(grap|news|ban(ned)?|advisor(y|ies)|warnings?|alerts?|"
    r"heat ?wave|cold ?wave|road (closure|closed|block)|roads? (closed|blocked|open)|closures?|landslides?|"
    r"snowfall|avalanche|school(s)? (closed|shut)|curfew)\b", re.IGNORECASE)


def needs_news(question: str) -> bool:
    return bool(NEWS_PATTERN.search(question))


# Trip questions get the Activity Planner only when they ask about timing (decided in code).
TIMING_PATTERN = re.compile(
    r"\b(when|what time|which time|timing|best time|good time|safe time|hours?|morning|afternoon|evening|"
    r"tonight|today|tomorrow|now|schedule|o'?clock|\d{1,2} ?(am|pm))\b", re.IGNORECASE)

# Internal names of the agent pipeline must never reach the user.
INTERNAL_WORDING = re.compile(
    r"\b(specialist(s|'s)? notes?|tool results?|best_hours|packing_checklist|web_result_ids|"
    r"source_ids?|the passages?|activity planner|research agent|environment agent|supervisor|"
    r"assistant writer|safety (&|and) verification)\b", re.IGNORECASE)
_INTERNAL_LEADS = re.compile(
    r"\b(according to|based on|from|per|as (shown|noted|listed) in) (the )?(specialist(s|'s)? notes?|tool results?|"
    r"passages?|best_hours|research agent|activity planner)\s*,?\s*", re.IGNORECASE)


def is_timing_question(question: str) -> bool:
    return bool(TIMING_PATTERN.search(question))


def clean_internal_wording(answer: str) -> str:
    """Safety net after review: drop lead-ins such as 'According to the specialist notes, '."""
    cleaned = _INTERNAL_LEADS.sub("", answer)
    # Re-capitalise a sentence whose lead-in was removed.
    return re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), cleaned)


def focus_labels(question: str, labels: list[str]) -> tuple[str, ...]:
    """The member labels the (pseudonymised) question names, e.g. ("Father",)."""
    return tuple(lbl for lbl in labels if re.search(rf"(?<!\w){re.escape(lbl)}(?!\w)", question, re.IGNORECASE))

EMERGENCY_REPLY = (
    "This may be a medical emergency. Please call 112 now or go to the nearest emergency department "
    "straight away. Do not wait for air quality or weather updates. EcoHealth cannot help in an emergency."
)
OUT_OF_SCOPE_REPLY = (
    "Sorry, I can only help with climate-health questions for you and your family: today's air, heat, cold "
    "and UV risks, the best time to go out, why a risk is high, trip health and general safety tips from "
    "approved sources. Could you ask me something like that?"
)
FALLBACK_INTRO = "I could not prepare a full answer right now, so here is the risk engine's summary for today."

_APOS = "['’]"
EMERGENCY_PATTERNS = [re.compile(p, re.IGNORECASE) for p in (
    r"\bchest (pain|tightness|pressure)\b",
    rf"\b(can{_APOS}?t|cannot|can not|unable to|not able to|struggling to) breathe?\b",
    r"\b(not breathing|stopped breathing|difficulty breathing|trouble breathing|gasping)\b",
    r"\b(faint(ed|ing)?|passed out|pass(es|ing)? out|unconscious|unresponsive)\b",
    r"\b(is|am|was|are|having|had) (having )?an? (heart attack|stroke|seizure)\b",
    r"\bconvulsions?\b",
    r"\b(lips|face) (turning|turned|are|is) (blue|grey|gray)\b",
    r"\b(severe|heavy) bleeding\b",
    r"\bchok(ed|ing) on\b",
    r"\b(suicid\w*|kill (myself|himself|herself))\b",
)]


def is_emergency(text: str) -> bool:
    return any(p.search(text) for p in EMERGENCY_PATTERNS)


# ---- structured outputs ----


class ChatPlan(BaseModel):
    intent: Intent
    reasoning: str = Field(min_length=3, max_length=400)
    steps: list[PlanStep] = Field(default_factory=list, max_length=MAX_SPECIALISTS)


class MemorySuggestionDraft(BaseModel):
    label: str | None = Field(default=None, max_length=40, description="The person's label, or null for the family.")
    text: str = Field(min_length=3, max_length=200, description="A preference, routine or habit; no health conditions.")


class ChatDraft(BaseModel):
    answer: str = Field(min_length=10, max_length=900, description="2-6 short sentences.")
    source_ids: list[str] = Field(default_factory=list, max_length=4)
    web_result_ids: list[int] = Field(default_factory=list, max_length=3,
                                      description="ids of the web_results the answer used; empty if none.")
    memory_suggestions: list[MemorySuggestionDraft] = Field(default_factory=list, max_length=2)


# ---- state, input and outcome ----


class ChatState(AgentState, total=False):
    question: str  # pseudonymised
    history: list[dict]  # [{role, content}] pseudonymised
    memory: list[str]  # pseudonymised
    intent: str
    emergency: bool
    out_of_scope: bool
    chat_draft: ChatDraft
    reply: dict
    fallback_agent: str  # which agent made the run fall back
    fallback_reason: str  # why (error kinds only, never text)


@dataclass
class ChatInput:
    question: str  # raw text (scrubbed here before any LLM call)
    history: list[dict] = field(default_factory=list)  # [{role, content}] oldest first, raw
    memory: list[dict] = field(default_factory=list)  # [{member_id | None, text}] raw


@dataclass
class ChatOutcome:
    content: str
    status: str  # done | fallback
    intent: str | None
    sources: list[dict]
    web_sources: list[dict]
    calendar_suggestions: list[dict]
    memory_suggestions: list[dict]  # [{member_id | None, text}]
    plan: dict
    agents_used: list[str]
    model: str | None
    tokens: dict[str, int] = field(default_factory=dict)
    error: str | None = None


# ---------------------------------------------------------------------------
# nodes
# ---------------------------------------------------------------------------


def make_gate(deps: RunDeps, raw_question: str):
    async def gate(state: ChatState, config: RunnableConfig) -> dict:
        if is_emergency(raw_question):  # checked on the raw text, before anything else
            await deps.recorder.emit("system", "review", "emergency words found: showing the emergency message",
                                     "No agents were run.")
            return {"emergency": True}
        return {}

    return gate


def _allowed(ctx: ToolContext) -> tuple[str, ...]:
    return ("environment", "activity_planner", "research") + (("travel",) if ctx.trip is not None else ())


def make_chat_supervisor(deps: RunDeps):
    async def search_first(state: ChatState, config: RunnableConfig) -> None:
        """Normal tool calling: the Supervisor may call web_search once for current news."""
        payload = {"question": state["question"], "area": deps.ctx.area,
                   "local_date": deps.ctx.now.astimezone(ZoneInfo(deps.ctx.timezone)).date().isoformat()}
        try:
            bound = deps.models["supervisor"].bind_tools([TOOLS["web_search"].schema()])
            reply = await bound.ainvoke(_messages(deps, prompts.CHAT_SUPERVISOR_WEB, payload,
                                                  prompts.SPECIALIST_RULES), config=config)
        except AIUnavailable:
            return
        for call in (reply.tool_calls or [])[:1]:
            await _run_tool(deps, "supervisor", call, {"web_search"})

    async def chat_supervisor(state: ChatState, config: RunnableConfig) -> dict:
        allowed = _allowed(deps.ctx)
        if deps.ctx.web_search is not None:
            await search_first(state, config)
        payload = {**_task(deps, state), "recent_messages": state.get("history", []),
                   "memory": state.get("memory", []), "trip_available": deps.ctx.trip is not None,
                   "specialists_available": list(allowed)}
        if deps.ctx.web_results:
            payload["web_results_found"] = [w["title"] for w in deps.ctx.web_results]

        def check(p: ChatPlan) -> list[str]:
            names = [s.agent for s in p.steps]
            problems = [f"steps: '{n}' is not available" for n in names if n not in allowed]
            if len(names) > MAX_SPECIALISTS:
                problems.append(f"steps: at most {MAX_SPECIALISTS} specialists")
            if len(set(names)) != len(names):
                problems.append("steps: use each specialist at most once")
            if p.intent == "out_of_scope" and names:
                problems.append("steps: give no steps for out_of_scope")
            if p.intent != "out_of_scope" and "research" not in names:
                problems.append("steps: research is needed for every in-scope question")
            return problems

        started = time.perf_counter()
        try:
            result = await ainvoke_structured(deps.models["supervisor"], ChatPlan,
                                              _messages(deps, prompts.CHAT_SUPERVISOR, payload),
                                              validator=check, config=config)
        except AIUnavailable as exc:
            await deps.recorder.emit("supervisor", "error", "could not make a plan", "AI provider unavailable")
            return {"fallback_note": fcfg.TEMPLATE_NOTE, "error": f"supervisor: {type(exc).__name__}",
                    "agents_used": ["supervisor"], "fallback_agent": "supervisor",
                    "fallback_reason": _reason(exc)}
        plan = result.value
        steps = [{"agent": s.agent, "why": s.why} for s in plan.steps]
        if plan.intent == "trip_question" and not is_timing_question(state["question"]):
            if any(s["agent"] == "activity_planner" for s in steps):
                steps = [s for s in steps if s["agent"] != "activity_planner"]
                await deps.recorder.emit("supervisor", "plan",
                                         "Activity Planner not needed: the trip question is not about timing")
        took = int((time.perf_counter() - started) * 1000)
        if plan.intent == "out_of_scope":
            await deps.recorder.emit("supervisor", "plan", "intent: out of scope (polite redirect, no agents)",
                                     plan.reasoning, took)
            return {"intent": plan.intent, "out_of_scope": True, "plan": {"intent": plan.intent,
                    "reasoning": plan.reasoning, "steps": []}, "agents_used": ["supervisor"]}
        order = " → ".join(AGENT_NAMES[s["agent"]] for s in steps)
        detail = plan.reasoning + "\n" + "\n".join(f"- {AGENT_NAMES[s['agent']]}: {s['why']}" for s in steps)
        await deps.recorder.emit("supervisor", "plan", f"intent {plan.intent}; plan: {order}", detail, took)
        return {"intent": plan.intent, "plan": {"intent": plan.intent, "reasoning": plan.reasoning, "steps": steps},
                "queue": steps, "agents_used": ["supervisor"]}

    return chat_supervisor


def _sentences(text: str) -> int:
    return len([s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s])


def _is_trip(state: ChatState) -> bool:
    return state.get("intent") == "trip_question"


def _chat_measurements(deps: RunDeps, state: ChatState) -> Any:
    """Trip questions: trip-stop values only (never home readings); otherwise home values."""
    ctx = deps.ctx
    if not _is_trip(state):
        return _measurements(deps, state)
    if ctx.plan is None:
        return []
    return [{"place": ctx.pmap.scrub(s.place, 60), "elevation_m": s.elevation_m, "max_aqi": s.air_quality.max_aqi,
             "min_c": s.weather.min_c, "max_c": s.weather.max_c, "max_uv": s.weather.max_uv} for s in ctx.plan.stops]


def _reason(exc: AIUnavailable) -> str:
    return "; ".join(exc.attempts) or exc.reason


def _kinds(exc: AIUnavailable) -> set[str]:
    return {a.split(": ", 1)[-1] for a in exc.attempts}


def make_assistant(deps: RunDeps):
    writer_model = (deps.models or {}).get("chat_writer") or (deps.models or {}).get("advisor")

    async def assistant(state: ChatState, config: RunnableConfig) -> dict:
        ctx = deps.ctx
        if not ctx.passages:  # the Research agent failed: search once with the question (same tool)
            call = {"name": "search_health_knowledge", "args": {"query": state["question"][:200]}}
            await _run_tool(deps, "research", call, {"search_health_knowledge"}, capped=False)
        if not ctx.passages:
            await deps.recorder.emit("assistant", "error", "no approved health passage to answer from")
            return {"fallback_note": fcfg.TEMPLATE_NOTE, "fallback_agent": "assistant",
                    "fallback_reason": "no approved health passage"}
        await deps.recorder.emit("supervisor", "handoff", "handed off to the Assistant writer to answer")
        passages = list(ctx.passages.values())[:MAX_PASSAGES_TOTAL]
        payload: dict[str, Any] = {
            **_task(deps, state),
            "intent": state.get("intent"),
            "local_time": ctx.now.astimezone(ZoneInfo(ctx.timezone)).strftime("%a %H:%M"),
            "recent_messages": state.get("history", []),
            "memory": state.get("memory", []),
            "measurements": _chat_measurements(deps, state),
            "best_hours": {} if _is_trip(state) else _best_hours(deps),
            "specialist_notes": {k: v for k, v in state.get("notes", {}).items() if v},
            "passages": [{"source_id": r.source_id, "title": r.title, "text": r.text[:WRITER_PASSAGE_CHARS]}
                         for r in passages],
        }
        if _is_trip(state) and ctx.plan is not None:
            payload["packing_checklist"] = list(ctx.plan.packing_checklist)
        if ctx.web_results:
            payload["web_results"] = [{"id": i, "title": w["title"], "published_date": w["published_date"],
                                       "snippet": w["snippet"]} for i, w in enumerate(ctx.web_results, 1)]
        if ctx.calendar:
            payload["calendar_suggestions"] = ctx.calendar
        if state.get("review_problems") and state.get("chat_draft") is not None:
            payload["previous_answer"] = state["chat_draft"].answer
            payload["revision_feedback"] = state["review_problems"]
        ids = {r.source_id for r in passages}
        labels = set(ctx.members)
        web_ids = set(range(1, len(ctx.web_results) + 1))

        def checker(max_sentences: int):
            def check(d: ChatDraft) -> list[str]:
                problems = [f"source_ids: '{i}' is not in the passages" for i in d.source_ids if i not in ids]
                problems += [f"web_result_ids: {i} is not a web result id" for i in d.web_result_ids if i not in web_ids]
                if re.search(r"\bweb results?\b", d.answer, re.IGNORECASE) and not d.web_result_ids:
                    problems.append("web_result_ids: list the web results you used, or do not mention them")
                n = _sentences(d.answer)
                if n < 2 or n > max_sentences:
                    problems.append(f"answer: write 2-{max_sentences} sentences (you wrote {n})")
                problems += [f"memory_suggestions: unknown label '{m.label}'" for m in d.memory_suggestions
                             if m.label is not None and m.label not in labels]
                return problems
            return check

        def short_payload() -> dict:
            """Last try: less context and a shorter answer (no history, memory or notes)."""
            out = {k: v for k, v in payload.items() if k not in ("recent_messages", "memory", "specialist_notes")}
            out["passages"] = [{**p, "text": p["text"][:250]} for p in payload["passages"][:3]]
            return out

        started = time.perf_counter()
        tries = (("normal", payload, prompts.CHAT_WRITER, MAX_ANSWER_SENTENCES),
                 ("retry", payload, prompts.CHAT_WRITER, MAX_ANSWER_SENTENCES),
                 ("short", None, prompts.CHAT_WRITER + "\n" + prompts.CHAT_WRITER_SHORT, SHORT_ANSWER_SENTENCES))
        result = None
        for n, (mode, body, prompt, max_sentences) in enumerate(tries):
            try:
                result = await ainvoke_structured(writer_model, ChatDraft,
                                                  _messages(deps, prompt, body if body is not None else short_payload()),
                                                  validator=checker(max_sentences), config=config)
                break
            except AIUnavailable as exc:
                kinds = _kinds(exc)
                if n == len(tries) - 1 or not kinds & set(WRITER_RETRY_KINDS):
                    await deps.recorder.emit("assistant", "error", "could not write the answer",
                                             f"AI provider unavailable ({_reason(exc)})")
                    return {"fallback_note": fcfg.TEMPLATE_NOTE, "error": f"assistant: {type(exc).__name__}",
                            "fallback_agent": "assistant", "fallback_reason": f"{mode} try: {_reason(exc)}"}
                wait = min(exc.retry_after if exc.retry_after is not None else WRITER_DEFAULT_WAIT_SECONDS,
                           WRITER_MAX_WAIT_SECONDS)
                after = "the same answer again" if tries[n + 1][0] == "retry" else "a shorter answer"
                await deps.recorder.emit("assistant", "error", f"writing failed ({', '.join(sorted(kinds))}); "
                                         f"trying {after} in {wait:.0f} s", _reason(exc))
                await asyncio.sleep(wait)
        await deps.recorder.emit("assistant", "handoff", "wrote the answer and sent it to Safety & Verification",
                                 result.value.answer, int((time.perf_counter() - started) * 1000))
        return {"chat_draft": result.value, "draft_model": f"{result.provider}/{result.model}",
                "agents_used": _with(list(state.get("agents_used", [])), "assistant")}

    return assistant


_POSSESSIVE_CONDITION = re.compile(
    r"\b(his|her|their|your)\s+(asthma|copd|heart (disease|condition|problem)|diabetes|condition|illness|disease|"
    r"lung (disease|condition|problem)|pregnancy|allerg\w*)\b", re.IGNORECASE)


def answer_problems(answer: str, ctx: ToolContext) -> list[str]:
    """Chat-specific rules checked in code (fixable by one revision)."""
    out = []
    m = _POSSESSIVE_CONDITION.search(answer)
    if m:
        out.append(f"do not say a person has a condition ('{m.group(0)}'); write 'people with ...' instead")
    internal = INTERNAL_WORDING.search(answer)
    if internal:
        out.append(f"do not mention internal names ('{internal.group(0)}'); state the facts directly")
    if re.search(r"\bcalendar\b", answer, re.IGNORECASE) and not ctx.calendar:
        out.append("no calendar event was suggested: do not mention one")
    return out


def make_chat_verifier(deps: RunDeps):
    async def chat_verifier(state: ChatState, config: RunnableConfig) -> dict:
        draft = state["chat_draft"]
        used = _with(list(state.get("agents_used", [])), "verifier")
        started = time.perf_counter()
        problems = [f"{v.message} ('{v.excerpt}')" for v in check_text(draft.answer) + check_percentages(draft.answer)]
        problems += answer_problems(draft.answer, deps.ctx)
        problems += chat_draft_problems(deps.ctx, question=state["question"], answer=draft.answer,
                                        trip=_is_trip(state), baseline=state.get("baseline", {}))
        missing: list[str] = []
        if problems:
            await deps.recorder.emit("verifier", "review", f"rule filter found {len(problems)} problem(s)",
                                     "\n".join(problems[:5]))
        else:
            payload = {
                "question": state["question"],
                "levels": {p["label"]: p["level"] for p in state["people"]},
                "measurements": _chat_measurements(deps, state),
                "best_hours": {} if _is_trip(state) else _best_hours(deps),
                "passages": [{"source_id": r.source_id, "text": r.text[:REVIEW_PASSAGE_CHARS]}
                             for r in deps.ctx.passages.values()],
                "web_results": [{"title": w["title"], "snippet": w["snippet"]} for w in deps.ctx.web_results],
                "answer": draft.answer,
            }
            try:
                try:
                    verdict = (await ainvoke_structured(deps.models["verifier"], Verdict,
                                                        _messages(deps, prompts.CHAT_VERIFIER, payload),
                                                        config=config)).value
                except AIUnavailable:  # e.g. one bad JSON reply after rate limits: one more try
                    verdict = (await ainvoke_structured(deps.models["verifier"], Verdict,
                                                        _messages(deps, prompts.CHAT_VERIFIER, payload),
                                                        config=config)).value
            except AIUnavailable as exc:  # the safety review can never be skipped
                await deps.recorder.emit("verifier", "error", "could not review the answer", "AI provider unavailable")
                return {"fallback_note": fcfg.TEMPLATE_NOTE, "error": f"verifier: {type(exc).__name__}",
                        "agents_used": used, "fallback_agent": "verifier", "fallback_reason": _reason(exc)}
            missing = list(verdict.missing_data)
            if not verdict.safe or not verdict.grounded:
                problems = list(verdict.problems) or [
                    "the answer is not safe" if not verdict.safe else "a claim is not supported by the passages"]
        took = int((time.perf_counter() - started) * 1000)
        if not problems:
            await deps.recorder.emit("verifier", "review", "approved: safe, and every claim has evidence",
                                     ("Missing data: " + "; ".join(missing)) if missing else None, took)
            return {"approved": True, "review_problems": [], "missing_data": missing, "agents_used": used}
        revisions = state.get("revisions", 0)
        if revisions >= MAX_CHAT_REVISIONS:
            await deps.recorder.emit("verifier", "review", f"rejected the answer again ({len(problems)} problem(s))",
                                     "\n".join(problems[:5]), took)
            return {"fallback_note": fcfg.TEMPLATE_NOTE, "approved": False, "agents_used": used,
                    "fallback_agent": "verifier", "fallback_reason": "rejected after the revision: "
                    + "; ".join(problems[:3])}
        await deps.recorder.emit("verifier", "revise", "sent the answer back to the Assistant writer (revision 1 of 1)",
                                 "\n".join(problems[:5]), took)
        return {"approved": False, "review_problems": problems, "revisions": revisions + 1, "agents_used": used}

    return chat_verifier


def _template_reply(deps: RunDeps, state: ChatState) -> str:
    """Safe reply from the risk engine only (no LLM text)."""
    fill_safe_hours(deps.ctx)
    lines = [FALLBACK_INTRO]
    for p in state.get("people", []):
        if p.get("level") is None:
            lines.append(f"{p['label']}: no risk level (environmental data is missing).")
            continue
        factors = ", ".join(f.replace("_", " ") for f in p.get("top_factors", [])) or "no main factor"
        text = f"{p['label']}: {p['level']} today, mainly {factors}."
        best = (deps.ctx.safe_hours.get(p["label"]) or {}).get("best", [])
        if best:
            text += f" Best time to go out: {best[0]['start_local']}-{best[0]['end_local']}."
        lines.append(text)
    lines.append("Please open today's advice for details, and ask a doctor about any health concern.")
    return " ".join(lines)


def memory_text_allowed(text: str) -> bool:
    """Memory is for preferences, routines and habits: never health conditions or unsafe text."""
    words = text.lower().replace("_", " ")
    if any(c.replace("_", " ") in words for c in APPROVED_CONDITIONS) or re.search(r"\b(asthma|copd|diabet|heart|"
                                                                                  r"pregnan|allerg)", words):
        return False
    return not check_text(text)


def make_finish(deps: RunDeps):
    async def finish(state: ChatState, config: RunnableConfig) -> dict:
        ctx = deps.ctx
        base = {"intent": state.get("intent"), "sources": [], "web_sources": [], "calendar_suggestions": [],
                "memory_suggestions": [], "model": None}
        if state.get("emergency"):
            await deps.recorder.emit("system", "final", "showing the emergency message")
            return {"reply": {**base, "intent": "emergency", "content": EMERGENCY_REPLY, "status": "done"}}
        if state.get("out_of_scope") and not state.get("fallback_note"):
            await deps.recorder.emit("system", "final", "answered with a polite redirect (out of scope)")
            return {"reply": {**base, "content": OUT_OF_SCOPE_REPLY, "status": "done"}}
        draft = state.get("chat_draft")
        if not state.get("approved") or state.get("fallback_note") or draft is None:
            agent = state.get("fallback_agent") or ("system" if deps.models is None else "unknown")
            reason = state.get("fallback_reason") or (deps.skip_note if deps.models is None else None) \
                or state.get("fallback_note") or "no approved answer"
            await deps.recorder.emit("system", "error", f"fell back to the risk engine summary (agent: {agent})",
                                     f"agent={agent}; reason={reason}"[:1000])
            logger.info("chat run fell back: agent=%s reason=%s", agent, reason[:300])
            await deps.recorder.emit("system", "final", "showing a safe summary from the risk engine",
                                     state.get("fallback_note"))
            return {"reply": {**base, "content": _template_reply(deps, state), "status": "fallback"}}
        retrieved = {r.source_id for r in ctx.passages.values()}
        ids = [i for i in dict.fromkeys(draft.source_ids) if i in retrieved and i in fcfg.SOURCES][:3]
        if not ids:  # the answer is grounded in the passages the verifier saw
            ids = [i for i in dict.fromkeys(r.source_id for r in ctx.passages.values()) if i in fcfg.SOURCES][:2]
        sources, seen = [], set()
        for i in ids:  # no duplicates (same publication listed twice)
            ref = fcfg.SOURCES[i]
            key = (ref.publisher, ref.title, ref.url)
            if key not in seen:
                seen.add(key)
                sources.append({"id": i, **ref.model_dump()})
        memory = [{"label": m.label if m.label in ctx.members else None, "text": " ".join(m.text.split())}
                  for m in draft.memory_suggestions if memory_text_allowed(m.text)]
        # Web links only for the results the writer marked as used (not every search hit).
        web = [ctx.web_results[i - 1] for i in dict.fromkeys(draft.web_result_ids) if 1 <= i <= len(ctx.web_results)]
        await deps.recorder.emit("system", "final", "answer ready: written by AI, approved by Safety & Verification")
        return {"reply": {**base, "content": clean_internal_wording(draft.answer), "status": "done",
                          "sources": sources,
                          "web_sources": web, "calendar_suggestions": list(ctx.calendar),
                          "memory_suggestions": memory, "model": state.get("draft_model")}}

    return finish


# ---------------------------------------------------------------------------
# graph
# ---------------------------------------------------------------------------


def _after_gate(state: ChatState) -> str:
    return "finish" if state.get("emergency") else "prepare"


def _after_prepare(state: ChatState) -> str:
    return "finish" if state.get("fallback_note") or not state.get("people") else "chat_supervisor"


def _after_supervisor(state: ChatState) -> str:
    return "finish" if state.get("fallback_note") or state.get("out_of_scope") else "dispatch"


def _route_dispatch(state: ChatState) -> str:
    return state["current"].get("agent") or "assistant"


def _after_assistant(state: ChatState) -> str:
    return "finish" if state.get("fallback_note") else "verifier"


def _after_verifier(state: ChatState) -> str:
    return "finish" if state.get("approved") or state.get("fallback_note") else "assistant"


def build_chat_graph(deps: RunDeps, raw_question: str):
    g = StateGraph(ChatState)
    g.add_node("gate", make_gate(deps, raw_question))
    g.add_node("prepare", make_prepare(deps))
    g.add_node("chat_supervisor", make_chat_supervisor(deps))
    g.add_node("dispatch", dispatch)
    for name in SPECIALISTS:
        g.add_node(name, make_specialist(deps, name))
        g.add_edge(name, "dispatch")
    g.add_node("assistant", make_assistant(deps))
    g.add_node("verifier", make_chat_verifier(deps))
    g.add_node("finish", make_finish(deps))
    g.add_edge(START, "gate")
    g.add_conditional_edges("gate", _after_gate, ["prepare", "finish"])
    g.add_conditional_edges("prepare", _after_prepare, ["chat_supervisor", "finish"])
    g.add_conditional_edges("chat_supervisor", _after_supervisor, ["dispatch", "finish"])
    g.add_conditional_edges("dispatch", _route_dispatch, [*SPECIALISTS, "assistant"])
    g.add_conditional_edges("assistant", _after_assistant, ["verifier", "finish"])
    g.add_conditional_edges("verifier", _after_verifier, ["assistant", "finish"])
    g.add_edge("finish", END)
    return g.compile()


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------


def _tokens(handler: UsageMetadataCallbackHandler) -> dict[str, int]:
    totals = {"input": 0, "output": 0, "total": 0}
    for u in (handler.usage_metadata or {}).values():
        totals["input"] += int(u.get("input_tokens", 0))
        totals["output"] += int(u.get("output_tokens", 0))
        totals["total"] += int(u.get("total_tokens", 0))
    return totals


def pseudonymise(ctx: ToolContext, chat: ChatInput) -> tuple[str, list[dict], list[str]]:
    """Question, last messages and memory as the LLM may see them (names -> labels)."""
    labels = {m.id: label for label, m in ctx.members.items()}
    question = ctx.pmap.scrub(chat.question, 1000)
    # "family" / "assistant" (not "user"): a plain word like "user" could equal part of a real name.
    history = [{"from": "family" if h["role"] == "user" else "assistant", "text": ctx.pmap.scrub(h["content"], 300)}
               for h in chat.history[-HISTORY_MESSAGES:]]
    memory = []
    for item in chat.memory[:20]:
        who = labels.get(item.get("member_id")) if item.get("member_id") else None
        memory.append(f"{who}: {ctx.pmap.scrub(item['text'], 200)}" if who else ctx.pmap.scrub(item["text"], 200))
    return question, history, memory


async def run_chat(ctx: ToolContext, recorder: EventRecorder, models: dict | None, chat: ChatInput, *,
                   skip_note: str | None = None) -> ChatOutcome:
    ctx.now = ctx.now.replace(microsecond=0)
    ctx.chat = True
    ctx.max_tool_calls = MAX_TOOL_CALLS
    deps = RunDeps(ctx=ctx, recorder=recorder, models=models, skip_note=skip_note)
    usage = UsageMetadataCallbackHandler()
    config = trace_config(run_name="agents_chat", extra_tags=["scope:chat", "phase:3"])
    config["callbacks"] = [*config.get("callbacks", []), usage]
    config["recursion_limit"] = RECURSION_LIMIT
    question, history, memory = pseudonymise(ctx, chat)
    ctx.focus_labels = focus_labels(question, list(ctx.members))
    if ctx.web_search is not None and not needs_news(chat.question):
        ctx.web_search = None  # no news intent: web_search is not offered to any agent in this run
    state: ChatState = {"kind": "daily", "question": question, "history": history, "memory": memory}
    final = await build_chat_graph(deps, chat.question).ainvoke(state, config=config)
    reply = final["reply"]
    names = {label: m.name for label, m in ctx.members.items() if m.name}

    def n(text: str) -> str:
        return with_names(text, names)

    calendar = [{**e, "title": n(e["title"]), "note": n(e["note"])} for e in reply["calendar_suggestions"]]
    memory_out = [{"member_id": ctx.members[m["label"]].id if m["label"] else None, "text": n(m["text"])}
                  for m in reply["memory_suggestions"]]
    outcome = ChatOutcome(
        content=n(reply["content"]), status=reply["status"], intent=reply.get("intent"), sources=reply["sources"],
        web_sources=reply["web_sources"], calendar_suggestions=calendar, memory_suggestions=memory_out,
        plan=final.get("plan") or {}, agents_used=list(final.get("agents_used") or []), model=reply.get("model"),
        tokens=_tokens(usage), error=final.get("error"),
    )
    logger.info("chat run: intent=%s status=%s agents=%s tokens total=%d%s", outcome.intent, outcome.status,
                ",".join(outcome.agents_used) or "-", outcome.tokens["total"],
                f" error={outcome.error}" if outcome.error else "")
    return outcome
