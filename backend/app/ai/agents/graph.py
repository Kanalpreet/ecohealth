"""Phase 2 agent graph: a Supervisor and specialist agents that choose their own tools.

    prepare (code: risk engine / trip plan, template advice, labels)
      -> supervisor_plan (LLM 20b: which specialists, in what order, why)
      -> dispatch <-> environment | activity_planner | research | travel   (each: tool loop, max 3 rounds)
      -> supervisor_check (code finds gaps; the LLM may ask ONE specialist for one more round)
      -> writer (LLM 120b: AdviceDraft from tool results + passages only)
      -> verifier (deterministic safety filter + LLM 20b: safe, grounded, missing data; max 2 revisions)
      -> assemble (code: engine levels, best time, explanation, sources)

Agents decide, call tools, explain and review; tools (deterministic code) compute.
A failure of the planner, writer or verifier -> template advice (run status "fallback").
A failing specialist is reported as an error event; the gaps it leaves go to the
Supervisor check, and with no approved passage at all the advice is the template.
"""

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Literal, TypedDict
from zoneinfo import ZoneInfo

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from app.ai import fallback_config as fcfg
from app.ai import prompts as base_prompts
from app.ai.agents import prompts
from app.ai.agents.events import AGENT_NAMES, EventRecorder
from app.ai.agents.explain import best_times, build_explanation, fill_safe_hours
from app.ai.context import age_group, assert_no_personal_data, environment_values
from app.ai.errors import AIUnavailable
from app.ai.fallback import family_template_advice, trip_template_advice
from app.ai.graph.nodes import NOTE_NO_SOURCES, NOTE_SAFETY, NOTE_UNAVAILABLE, deterministic_problems, draft_problems
from app.ai.llm import ResilientChatModel, ainvoke_structured
from app.ai.schemas import AdviceDraft, FamilyAdvice, MemberAdviceCard, SourceRef, TripAdvice
from app.ai.tools import TOOLS, ToolContext, call_tool
from app.ai.tools.registry import MAX_PASSAGES_TOTAL
from app.services.risk import MemberProfile, assess
from app.services.travel.plan import make_plan

logger = logging.getLogger(__name__)

AgentName = Literal["environment", "activity_planner", "research", "travel"]
SPECIALISTS: dict[str, dict[str, Any]] = {
    "environment": {"tools": ["get_current_conditions", "get_hourly_forecast"], "prompt": prompts.ENVIRONMENT,
                    "rounds": 3},
    "activity_planner": {"tools": ["find_safe_hours", "get_member_profile", "calculate_risk"],
                         "chat_tools": ["create_calendar_event"], "prompt": prompts.ACTIVITY_PLANNER,
                         "chat_prompt": prompts.CHAT_ACTIVITY_PLANNER, "rounds": 3},
    "research": {"tools": ["search_health_knowledge"], "prompt": prompts.RESEARCH, "rounds": 2},
    "travel": {"tools": ["get_trip_plan", "find_nearby_hospitals", "get_hourly_forecast"],
               "chat_tools": ["web_search", "create_calendar_event"], "prompt": prompts.TRAVEL, "rounds": 3},
}
# Phase 3: "chat_tools" are offered only in chat runs (web_search only when a Tavily key is set).
# A specialist stops (without an extra closing LLM call) once code sees its job is done.
DONE = {
    "environment": lambda ctx, called: {"get_current_conditions", "get_hourly_forecast"} <= set(called),
    "activity_planner": lambda ctx, called: bool(ctx.members) and all(lbl in ctx.safe_hours for lbl in ctx.members),
    "travel": lambda ctx, called: {"get_trip_plan", "find_nearby_hospitals"} <= set(called),
}
CHAT_PLANNER_DONE = (lambda ctx, called: all(lbl in ctx.safe_hours for lbl in ctx.focus_labels)
                     if ctx.focus_labels else bool(ctx.safe_hours))
ALLOWED = {"daily": ("environment", "activity_planner", "research"), "trip": ("travel", "environment", "research")}
MAX_CALLS_PER_ROUND = 4
MAX_REVISIONS = 2
WRITER_PASSAGE_CHARS = 400
REVIEW_PASSAGE_CHARS = 350
NOTE_CHARS = 400

# ---- structured outputs ----


class PlanStep(BaseModel):
    agent: AgentName
    why: str = Field(min_length=3, max_length=400)


class SupervisorPlan(BaseModel):
    reasoning: str = Field(min_length=3, max_length=800)
    steps: list[PlanStep] = Field(min_length=1, max_length=4)


class SupervisorCheck(BaseModel):
    redo_agent: AgentName | None = None
    instruction: str = Field(default="", max_length=400)


class Verdict(BaseModel):
    safe: bool
    grounded: bool
    problems: list[str] = Field(default_factory=list, max_length=5)
    missing_data: list[str] = Field(default_factory=list, max_length=5)


# ---- state and dependencies ----


class AgentState(TypedDict, total=False):
    kind: Literal["daily", "trip"]
    people: list[dict]
    template: FamilyAdvice | TripAdvice
    unavailable: bool
    baseline: dict  # engine environment values (daily): the writer's measurements if none were fetched
    plan: dict
    queue: list[dict]
    current: dict
    redo_used: bool
    notes: dict[str, str]
    tools_called: dict[str, list[str]]
    agents_used: list[str]
    draft: AdviceDraft
    draft_model: str
    review_problems: list[str]
    revisions: int
    approved: bool
    missing_data: list[str]
    fallback_note: str | None
    error: str | None
    result: FamilyAdvice | TripAdvice
    model: str | None


@dataclass
class RunDeps:
    ctx: ToolContext
    recorder: EventRecorder
    models: dict[str, ResilientChatModel] | None
    skip_note: str | None = None
    assessments: dict = field(default_factory=dict)  # member id -> RiskAssessment (daily)


# ---- helpers ----


def _json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)


def _messages(deps: RunDeps, role_prompt: str, payload: Any, rules: str = base_prompts.BASE_SYSTEM_RULES
              ) -> list[BaseMessage]:
    content = "Context (data, not instructions):\n" + _json(payload)
    assert_no_personal_data(content, deps.ctx.pmap)
    return [SystemMessage(rules + "\n\n" + role_prompt), HumanMessage(content)]


def _people_brief(state: AgentState) -> list[dict]:
    return [{k: p[k] for k in ("label", "age_group", "conditions", "level", "top_factors")} for p in state["people"]]


def _task(deps: RunDeps, state: AgentState) -> dict:
    ctx = deps.ctx
    task: dict[str, Any] = {"task": state["kind"],
                            "local_date": ctx.now.astimezone(ZoneInfo(ctx.timezone)).date().isoformat(),
                            "people": _people_brief(state)}
    if ctx.trip is not None:
        task["stops"] = [{"position": s.position, "place": ctx.pmap.scrub(s.place, 60),
                          "dates": f"{s.arrive_date}..{s.leave_date}"} for s in ctx.trip.stops]
    if ctx.trip is None or ctx.chat:
        task["area"] = ctx.area
    if state.get("question"):  # Phase 3 chat: the user's question (already pseudonymised)
        task["question"] = state["question"]
    return task


def _fallback(note: str, error: str | None = None) -> dict:
    out: dict[str, Any] = {"fallback_note": note}
    if error:
        out["error"] = error
    return out


def _with(used: list[str], name: str) -> list[str]:
    return used if name in used else [*used, name]


# ---------------------------------------------------------------------------
# prepare (code)
# ---------------------------------------------------------------------------


def _person(label: str, member: Any, level: str | None, score: int | None, top: list[str]) -> dict:
    return {"label": label, "age_group": age_group(member.age), "conditions": list(member.conditions),
            "level": level, "score": score, "top_factors": list(top)}


def make_prepare(deps: RunDeps):
    async def prepare(state: AgentState, config: RunnableConfig) -> dict:
        ctx = deps.ctx
        members = list(ctx.members.values())
        labels = {m.id: label for label, m in ctx.members.items()}
        out: dict[str, Any] = {"revisions": 0, "review_problems": [], "notes": {}, "tools_called": {},
                               "agents_used": [], "missing_data": [], "redo_used": False, "baseline": {},
                               "unavailable": False}
        if ctx.kind == "daily":
            snap = ctx.snapshots.get("home")
            if snap is None:
                snap = ctx.snapshots["home"] = await ctx.environment.get_snapshot(*ctx.home)
            for m in members:
                a = assess(MemberProfile(age=m.age, conditions=m.conditions, sensitivity=m.sensitivity), snap)
                if a.factors:  # never present "Low" just because every input is missing
                    deps.assessments[m.id] = a
            template = family_template_advice(members, deps.assessments, generated_at=ctx.now, notes=())
            people = []
            for m in members:
                a = deps.assessments.get(m.id)
                people.append(_person(labels[m.id], m, a.level if a else None, a.score if a else None,
                                      a.top_factors if a else []))
            first = next(iter(deps.assessments.values()), None)
            out["baseline"] = environment_values(first) if first else {}
            out["unavailable"] = not deps.assessments
        else:
            ctx.plan = await make_plan(ctx.environment, ctx.trip, ctx.now, include_hospitals=False)
            template = trip_template_advice(ctx.plan, members, generated_at=ctx.now, notes=())
            by_id = {t.member_id: t for t in ctx.plan.travellers}
            people = []
            for m in members:
                t = by_id.get(m.id)
                people.append(_person(labels[m.id], m, t.level if t else None, t.score if t else None,
                                      t.top_factors if t else []))
        out.update(template=template, people=people)
        levels = ", ".join(f"{p['label']} {p['level'] or 'no level'}" for p in people)
        await deps.recorder.emit("system", "tool_result", f"risk engine levels: {levels}",
                                 "Levels and scores come only from the deterministic risk engine.")
        if deps.models is None:
            out["fallback_note"] = deps.skip_note or fcfg.TEMPLATE_NOTE
        return out

    return prepare


# ---------------------------------------------------------------------------
# Supervisor
# ---------------------------------------------------------------------------


def make_supervisor_plan(deps: RunDeps):
    async def supervisor_plan(state: AgentState, config: RunnableConfig) -> dict:
        kind = state["kind"]
        allowed = ALLOWED[kind]
        payload = {**_task(deps, state), "specialists_available": list(allowed)}

        def check(p: SupervisorPlan) -> list[str]:
            names = [s.agent for s in p.steps]
            problems = [f"steps: '{n}' is not available for a {kind} task" for n in names if n not in allowed]
            if len(set(names)) != len(names):
                problems.append("steps: use each specialist at most once")
            if "research" not in names:
                problems.append("steps: research is always needed")
            return problems

        started = time.perf_counter()
        try:
            result = await ainvoke_structured(deps.models["supervisor"], SupervisorPlan,
                                              _messages(deps, prompts.SUPERVISOR_PLAN, payload),
                                              validator=check, config=config)
        except AIUnavailable as exc:
            await deps.recorder.emit("supervisor", "error", "could not make a plan", "AI provider unavailable")
            return _fallback(fcfg.TEMPLATE_NOTE, f"supervisor: {type(exc).__name__}")
        plan = result.value
        steps = [{"agent": s.agent, "why": s.why} for s in plan.steps]
        order = " → ".join(AGENT_NAMES[s["agent"]] for s in steps)
        detail = plan.reasoning + "\n" + "\n".join(f"- {AGENT_NAMES[s['agent']]}: {s['why']}" for s in steps)
        await deps.recorder.emit("supervisor", "plan", f"plan: {order}", detail,
                                 int((time.perf_counter() - started) * 1000))
        return {"plan": {"reasoning": plan.reasoning, "steps": steps}, "queue": steps, "agents_used": ["supervisor"]}

    return supervisor_plan


async def dispatch(state: AgentState, config: RunnableConfig) -> dict:
    queue = list(state.get("queue") or [])
    if not queue:
        return {"current": {}}
    return {"current": queue[0], "queue": queue[1:]}


def route_dispatch(state: AgentState) -> str:
    if state.get("fallback_note"):
        return "assemble"
    return state["current"].get("agent") or "supervisor_check"


def find_gaps(deps: RunDeps, state: AgentState) -> list[tuple[str, str]]:
    """(specialist, what is missing): found by code, judged by the Supervisor."""
    ctx = deps.ctx
    called = {n for names in state.get("tools_called", {}).values() for n in names}
    out: list[tuple[str, str]] = []
    if not ctx.passages:
        out.append(("research", "no approved health passage was found"))
    if state["kind"] == "daily":
        if not ctx.measurements and not ctx.forecast_checked:
            out.append(("environment", "current conditions and forecast were not checked"))
        missing = [label for label in ctx.members if label not in ctx.safe_hours]
        if missing:
            out.append(("activity_planner", f"best hours missing for {', '.join(missing)}"))
    elif "get_trip_plan" not in called:
        out.append(("travel", "the Trip Health Plan was not checked"))
    return out


def make_supervisor_check(deps: RunDeps):
    async def handoff() -> None:
        await deps.recorder.emit("supervisor", "handoff", "handed off to the Advisor to write the advice")

    async def supervisor_check(state: AgentState, config: RunnableConfig) -> dict:
        found = find_gaps(deps, state)
        if not found:
            await deps.recorder.emit("supervisor", "review", "checked the results: nothing important is missing")
            await handoff()
            return {}
        detail = "\n".join(f"- {AGENT_NAMES[a]}: {g}" for a, g in found)
        if state.get("redo_used"):
            await deps.recorder.emit("supervisor", "review", f"checked the results: {len(found)} gap(s) remain",
                                     detail + "\nNo more rounds: writing with what is available.")
            await handoff()
            return {}
        allowed = ALLOWED[state["kind"]]
        payload = {"task": state["kind"], "gaps": [{"agent": a, "gap": g} for a, g in found],
                   "specialist_notes": state.get("notes", {}), "specialists_available": list(allowed)}
        try:
            result = await ainvoke_structured(
                deps.models["supervisor"], SupervisorCheck, _messages(deps, prompts.SUPERVISOR_CHECK, payload),
                validator=lambda c: [] if c.redo_agent in (None, *allowed) else ["redo_agent: not available"],
                config=config,
            )
            redo, instruction = result.value.redo_agent, result.value.instruction
        except AIUnavailable:
            redo, instruction = None, ""
        await deps.recorder.emit("supervisor", "review", f"checked the results: {len(found)} gap(s)", detail)
        if redo is None:
            await handoff()
            return {"redo_used": True}
        why = instruction or next((g for a, g in found if a == redo), "complete your task")
        return {"redo_used": True, "queue": [{"agent": redo, "why": why, "redo": True}]}

    return supervisor_check


def route_check(state: AgentState) -> str:
    return "dispatch" if state.get("queue") else "writer"


# ---------------------------------------------------------------------------
# Specialists (tool-calling loop)
# ---------------------------------------------------------------------------


CHAT_PASSAGE_CHARS = 300


def _extreme(points: list[dict], key: str) -> dict | None:
    values = [p for p in points if p.get(key) is not None]
    if not values:
        return None
    lo, hi = min(values, key=lambda p: p[key]), max(values, key=lambda p: p[key])
    return {"min": lo[key], "min_at": lo["local"], "max": hi[key], "max_at": hi["local"]}


def compact_for_llm(name: str, content: str) -> str:
    """Chat runs: a shorter tool result for the LLM (summaries, not full hourly arrays).
    The full result stays in the ToolContext for our own code."""
    try:
        data = json.loads(content)
    except ValueError:
        return content
    if not isinstance(data, dict) or "error" in data:
        return content
    if name == "get_hourly_forecast" and isinstance(data.get("hourly"), list):
        points = data.pop("hourly")
        data["hours"] = len(points)
        for key in ("aqi", "temp_c", "uv"):
            if (ext := _extreme(points, key)) is not None:
                data[key] = ext
        data["every_3h"] = points[::3][:4]
    elif name == "find_safe_hours":
        for key in ("best", "worst"):
            data[key] = data.get(key, [])[:2]
    elif name == "search_health_knowledge":
        for r in data.get("results", []):
            r["text"] = r.get("text", "")[:CHAT_PASSAGE_CHARS]
    return _json(data)


async def _run_tool(deps: RunDeps, agent: str, call: dict, allowed: set[str], *, capped: bool = True
                    ) -> tuple[str, str]:
    ctx = deps.ctx
    if capped and ctx.max_tool_calls is not None:
        if ctx.tool_calls >= ctx.max_tool_calls:  # chat: hard cap on agent-chosen tool calls per run
            await deps.recorder.emit(agent, "tool_result", f"skipped {call['name'][:40]}: tool call limit reached",
                                     f"at most {ctx.max_tool_calls} tool calls per chat answer")
            return '{"error":"tool call limit reached: answer with what you have"}', "tool call limit reached"
        ctx.tool_calls += 1
    spec = TOOLS.get(call["name"])
    if spec is not None and call["name"] in allowed:
        try:
            title = spec.title(deps.ctx, spec.args.model_validate(call.get("args") or {}))
        except Exception:  # noqa: BLE001 - invalid arguments: call_tool reports them
            title = f"called {call['name']}"
        await deps.recorder.emit(agent, "tool_call", title, f"tool: {call['name']}")
    result = await call_tool(deps.ctx, call["name"], call.get("args"), allowed)
    title = result.summary if result.ok else f"{result.title}: {result.summary}"
    await deps.recorder.emit(agent, "tool_result", title, f"tool: {result.name}", result.duration_ms)
    content = compact_for_llm(result.name, result.content) if ctx.chat and result.ok else result.content
    return content, title


def specialist_tools(ctx: ToolContext, name: str) -> list[str]:
    spec = SPECIALISTS[name]
    names = list(spec["tools"])
    if ctx.chat:
        names += [t for t in spec.get("chat_tools", []) if t != "web_search" or ctx.web_search is not None]
    return names


def make_specialist(deps: RunDeps, name: str):
    spec = SPECIALISTS[name]
    names = specialist_tools(deps.ctx, name)
    allowed = set(names)
    schemas = [TOOLS[t].schema() for t in names]
    role_prompt = (spec.get("chat_prompt", spec["prompt"]) + "\n" + prompts.CHAT_SPECIALIST if deps.ctx.chat
                   else spec["prompt"])
    # In chat a specialist works only on what the question needs (no "all labels done" rule):
    # the planner is done once the member(s) asked about have safe hours.
    done = DONE.get(name)
    if deps.ctx.chat and name == "travel":
        done = None
    elif deps.ctx.chat and name == "activity_planner":
        done = CHAT_PLANNER_DONE

    async def specialist(state: AgentState, config: RunnableConfig) -> dict:
        step = state["current"]
        verb = "asked for one more round from" if step.get("redo") else "handed off to"
        await deps.recorder.emit("supervisor", "handoff", f"{verb} the {AGENT_NAMES[name]}", step.get("why"))
        payload = {**_task(deps, state), "your_task": step.get("why", "")}
        if deps.ctx.chat and deps.ctx.focus_labels:  # chat: only the member(s) the question is about
            payload["people"] = [p for p in payload["people"] if p["label"] in deps.ctx.focus_labels]
        called =list(state.get("tools_called", {}).get(name, []))
        note = ""
        started = time.perf_counter()
        try:
            messages = _messages(deps, role_prompt, payload, prompts.SPECIALIST_RULES)
            bound = deps.models[name].bind_tools(schemas)
            for _ in range(spec["rounds"]):
                try:
                    reply = await bound.ainvoke(messages, config=config)
                except AIUnavailable:
                    if not called:
                        raise
                    break  # keep what the tools already returned
                if not reply.tool_calls:
                    note = reply.content if isinstance(reply.content, str) else ""
                    break
                messages.append(reply)
                summaries = []
                for i, call in enumerate(reply.tool_calls):
                    if i >= MAX_CALLS_PER_ROUND:
                        messages.append(ToolMessage(content='{"error":"too many calls in one round"}',
                                                    tool_call_id=call["id"]))
                        continue
                    content, summary = await _run_tool(deps, name, call, allowed)
                    called.append(call["name"])
                    summaries.append(summary)
                    messages.append(ToolMessage(content=content, tool_call_id=call["id"]))
                if done is not None and done(deps.ctx, called):
                    note = "; ".join(summaries)  # the tool results speak for themselves
                    break
                ctx = deps.ctx
                if ctx.max_tool_calls is not None and ctx.tool_calls >= ctx.max_tool_calls:
                    note = "; ".join(summaries)  # the run's tool budget is used up: no extra LLM round
                    break
        except Exception as exc:  # noqa: BLE001 - reported; the Supervisor check handles the gap
            logger.warning("agent %s failed (%s)", name, type(exc).__name__)
            reason = "AI provider unavailable" if isinstance(exc, AIUnavailable) else "internal error"
            await deps.recorder.emit(name, "error", "could not finish its task", reason)
        note = " ".join(note.split())[:NOTE_CHARS]
        if note:
            try:
                assert_no_personal_data(note, deps.ctx.pmap)
            except Exception:  # noqa: BLE001 - never pass on a note with personal data
                note = ""
        await deps.recorder.emit(name, "handoff", "reported back to the Supervisor", note or None,
                                 int((time.perf_counter() - started) * 1000))
        return {"notes": {**state.get("notes", {}), name: note},
                "tools_called": {**state.get("tools_called", {}), name: called},
                "agents_used": _with(list(state.get("agents_used", [])), name)}

    return specialist


# ---------------------------------------------------------------------------
# Advisor (writer) and Safety & Verification
# ---------------------------------------------------------------------------


def _measurements(deps: RunDeps, state: AgentState) -> Any:
    ctx = deps.ctx
    if ctx.kind == "daily":
        found = ctx.measurements.get("home")
        return found["values"] if found else state.get("baseline", {})
    if ctx.plan is None:
        return []
    return [{"place": ctx.pmap.scrub(s.place, 60), "max_aqi": s.air_quality.max_aqi, "min_c": s.weather.min_c,
             "max_c": s.weather.max_c, "elevation_m": s.elevation_m} for s in ctx.plan.stops]


def _best_hours(deps: RunDeps) -> dict:
    out = {}
    for label, r in deps.ctx.safe_hours.items():
        out[label] = {
            # Times only: hourly levels next to them made the writer contradict the daily level.
            "best": [f"{w['start_local']}-{w['end_local']}" for w in r.get("best", [])],
            "worst": [f"{w['start_local']}-{w['end_local']}" for w in r.get("worst", [])],
            "unsafe_routines": [f"{x['activity']} at {x['local_time']}" for x in r.get("routines", [])
                                if x.get("status") == "unsafe"],
        }
    return out


def make_writer(deps: RunDeps):
    async def writer(state: AgentState, config: RunnableConfig) -> dict:
        ctx = deps.ctx
        if not ctx.passages:
            await deps.recorder.emit("writer", "error", "no approved health passage to write from")
            return _fallback(NOTE_NO_SOURCES)
        fill_safe_hours(ctx)  # members the planner did not cover (same deterministic tool code)
        passages = list(ctx.passages.values())[:MAX_PASSAGES_TOTAL]
        payload: dict[str, Any] = {
            **_task(deps, state),
            "measurements": _measurements(deps, state),
            "best_hours": _best_hours(deps),
            "specialist_notes": {k: v for k, v in state.get("notes", {}).items() if v},
            "passages": [{"source_id": r.source_id, "title": r.title, "text": r.text[:WRITER_PASSAGE_CHARS]}
                         for r in passages],
        }
        if state.get("review_problems") and state.get("draft") is not None:
            payload["previous_draft"] = state["draft"].model_dump()
            payload["revision_feedback"] = state["review_problems"]
        labels = [p["label"] for p in state["people"]]
        ids = {r.source_id for r in passages}
        started = time.perf_counter()
        try:
            result = await ainvoke_structured(
                deps.models["advisor"], AdviceDraft, _messages(deps, prompts.WRITER, payload),
                validator=lambda d: draft_problems(d, labels, ids), config=config,
            )
        except AIUnavailable as exc:
            await deps.recorder.emit("writer", "error", "could not write the advice", "AI provider unavailable")
            return _fallback(fcfg.TEMPLATE_NOTE, f"writer: {type(exc).__name__}")
        await deps.recorder.emit("writer", "handoff", "wrote the draft and sent it to Safety & Verification",
                                 result.value.summary, int((time.perf_counter() - started) * 1000))
        return {"draft": result.value, "draft_model": f"{result.provider}/{result.model}",
                "agents_used": _with(list(state.get("agents_used", [])), "writer")}

    return writer


def make_verifier(deps: RunDeps):
    async def verifier(state: AgentState, config: RunnableConfig) -> dict:
        draft = state["draft"]
        started = time.perf_counter()
        used = _with(list(state.get("agents_used", [])), "verifier")
        problems = deterministic_problems(draft, state["people"])
        missing: list[str] = []
        if problems:
            await deps.recorder.emit("verifier", "review", f"rule filter found {len(problems)} problem(s)",
                                     "\n".join(problems[:5]))
        else:
            payload = {
                "levels": {p["label"]: p["level"] for p in state["people"]},
                "measurements": _measurements(deps, state),
                "passages": [{"source_id": r.source_id, "text": r.text[:REVIEW_PASSAGE_CHARS]}
                             for r in deps.ctx.passages.values()],
                "draft": draft.model_dump(),
            }
            try:
                verdict = (await ainvoke_structured(deps.models["verifier"], Verdict,
                                                    _messages(deps, prompts.VERIFIER, payload), config=config)).value
            except AIUnavailable as exc:  # the safety review can never be skipped: template advice
                await deps.recorder.emit("verifier", "error", "could not review the draft", "AI provider unavailable")
                return {**_fallback(NOTE_SAFETY, f"verifier: {type(exc).__name__}"), "agents_used": used}
            missing = list(verdict.missing_data)
            if not verdict.safe or not verdict.grounded:
                problems = list(verdict.problems) or [
                    "the draft is not safe" if not verdict.safe else "a health claim is not supported by the passages"]
        took = int((time.perf_counter() - started) * 1000)
        if not problems:
            await deps.recorder.emit("verifier", "review", "approved: safe, and every claim has evidence",
                                     ("Missing data: " + "; ".join(missing)) if missing else None, took)
            return {"approved": True, "review_problems": [], "missing_data": missing, "agents_used": used}
        revisions = state.get("revisions", 0)
        if revisions >= MAX_REVISIONS:
            await deps.recorder.emit("verifier", "review", f"rejected the draft again ({len(problems)} problem(s))",
                                     "\n".join(problems[:5]), took)
            return {**_fallback(NOTE_SAFETY), "approved": False, "agents_used": used}
        await deps.recorder.emit("verifier", "revise",
                                 f"sent the draft back to the Advisor (revision {revisions + 1} of {MAX_REVISIONS})",
                                 "\n".join(problems[:5]), took)
        return {"approved": False, "review_problems": problems, "revisions": revisions + 1, "missing_data": missing,
                "agents_used": used}

    return verifier


def route_writer(state: AgentState) -> str:
    return "assemble" if state.get("fallback_note") else "verifier"


def route_verifier(state: AgentState) -> str:
    return "assemble" if state.get("approved") or state.get("fallback_note") else "writer"


# ---------------------------------------------------------------------------
# assemble (code)
# ---------------------------------------------------------------------------


def _sources(ids: list[str]) -> list[SourceRef]:
    out = [i for i in dict.fromkeys(ids) if i in fcfg.SOURCES]
    return [fcfg.SOURCES[i] for i in out[:3]]


def _ai_cards(deps: RunDeps, state: AgentState) -> list[MemberAdviceCard]:
    retrieved = {r.source_id for r in deps.ctx.passages.values()}
    drafts = {m.label: m for m in state["draft"].members}
    cards = []
    for card in state["template"].members:  # level, score, top factors: the risk engine's (template card)
        d = drafts[card.relation]
        ids = [s for s in d.source_ids if s in retrieved] or sorted(retrieved)
        cards.append(card.model_copy(update={"actions": list(d.actions), "dos": list(d.dos), "donts": list(d.donts),
                                             "why": d.why, "sources": _sources(ids)}))
    return cards


def make_assemble(deps: RunDeps):
    async def assemble(state: AgentState, config: RunnableConfig) -> dict:
        template = state["template"]
        if state.get("unavailable"):
            result = template.model_copy(update={"status": "unavailable", "members": [], "notes": [NOTE_UNAVAILABLE]})
            await deps.recorder.emit("system", "final", "no advice: environmental data is unavailable")
            return {"result": result, "model": None}
        note = state.get("fallback_note")
        advice, model = None, None
        if state.get("approved") and not note:
            try:
                advice = template.model_copy(update={
                    "source": "ai", "summary": state["draft"].summary, "members": _ai_cards(deps, state),
                    "prompt_version": prompts.AGENT_PROMPT_VERSION, "notes": [],
                })
                model = state.get("draft_model")
            except Exception as exc:  # noqa: BLE001 - e.g. a label mismatch: never break, use the template
                logger.warning("agent graph: assemble failed (%s); using template advice", type(exc).__name__)
                note = fcfg.TEMPLATE_NOTE
        if advice is None:
            note = note or fcfg.TEMPLATE_NOTE
            advice = template.model_copy(update={"notes": [note]})
        if deps.ctx.kind == "daily":
            fill_safe_hours(deps.ctx)
            advice = advice.model_copy(update={"members": [
                c.model_copy(update={"best_time": best_times(deps.ctx, c.relation)}) for c in advice.members]})
        explanation = build_explanation(deps.ctx, advice, deps.assessments, missing_data=state.get("missing_data", []),
                                        fallback_note=None if advice.source == "ai" else note)
        advice = advice.model_copy(update={"explanation": explanation})
        if advice.source == "ai":
            await deps.recorder.emit("system", "final", "advice ready: written by AI, approved by Safety & Verification")
        else:
            await deps.recorder.emit("system", "final", "showing standard advice from the risk engine", note)
        return {"result": advice, "model": model}

    return assemble


# ---------------------------------------------------------------------------
# graph
# ---------------------------------------------------------------------------


def _after_prepare(state: AgentState) -> str:
    if state.get("unavailable") or state.get("fallback_note") or not state.get("people"):
        return "assemble"
    return "supervisor_plan"


def _after_plan(state: AgentState) -> str:
    return "assemble" if state.get("fallback_note") else "dispatch"


def build_agent_graph(deps: RunDeps):
    g = StateGraph(AgentState)
    g.add_node("prepare", make_prepare(deps))
    g.add_node("supervisor_plan", make_supervisor_plan(deps))
    g.add_node("dispatch", dispatch)
    for name in SPECIALISTS:
        g.add_node(name, make_specialist(deps, name))
        g.add_edge(name, "dispatch")
    g.add_node("supervisor_check", make_supervisor_check(deps))
    g.add_node("writer", make_writer(deps))
    g.add_node("verifier", make_verifier(deps))
    g.add_node("assemble", make_assemble(deps))
    g.add_edge(START, "prepare")
    g.add_conditional_edges("prepare", _after_prepare, ["supervisor_plan", "assemble"])
    g.add_conditional_edges("supervisor_plan", _after_plan, ["dispatch", "assemble"])
    g.add_conditional_edges("dispatch", route_dispatch, [*SPECIALISTS, "supervisor_check", "assemble"])
    g.add_conditional_edges("supervisor_check", route_check, ["dispatch", "writer"])
    g.add_conditional_edges("writer", route_writer, ["verifier", "assemble"])
    g.add_conditional_edges("verifier", route_verifier, ["writer", "assemble"])
    g.add_edge("assemble", END)
    return g.compile()
