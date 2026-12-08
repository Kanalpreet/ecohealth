"""The nodes of the advice graph: 2 code nodes around 4 agents.

prepare (code) -> context_analyst -> health_knowledge -> advisor <-> safety_reviewer -> assemble (code)

Any exception inside an agent node is caught (guarded): the graph then goes straight to
assemble, which returns the template advice. Levels and scores are only ever copied from
the risk engine (via the template cards); agent output has no level or score field.
"""

import functools
import json
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig

from app.ai import fallback_config as fcfg
from app.ai import prompts
from app.ai.context import (
    LLMContext,
    PseudonymMap,
    age_group,
    assert_no_personal_data,
    build_family_context,
    build_pseudonyms,
    build_trip_context,
)
from app.ai.errors import AIUnavailable, PrivacyViolation
from app.ai.fallback import family_template_advice, trip_template_advice
from app.ai.graph.schemas import KnowledgeQueries, Situation, SafetyVerdict
from app.ai.graph.state import AdviceDeps, AdviceState, HomeInputs, MemberInput, Person, TripInputs
from app.ai.graph.tools import build_context_tools, measurements
from app.ai.knowledge import config as kcfg
from app.ai.knowledge.retrieval import KnowledgeResult
from app.ai.knowledge.tool import TOOL_NAME
from app.ai.llm import ainvoke_structured
from app.ai.safety import check_percentages, check_text
from app.ai.schemas import AdviceDraft, FamilyAdvice, MemberAdviceCard, SourceRef, TripAdvice
from app.services.risk import MemberProfile, assess, check_routines
from app.services.travel.plan import make_plan

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 2
MAX_TOOL_CALLS_PER_ROUND = 3
MAX_REVISIONS = 2
MAX_ACTIONS_AI = 4
PASSAGES_PER_QUERY = 2
MAX_PASSAGES = 5
MAX_SOURCES_PER_CARD = 3
REVIEW_PASSAGE_CHARS = 500

FACTOR_TOPIC = {"air_quality": "air_quality", "heat": "heat", "cold": "cold", "uv": "uv", "altitude": "altitude"}

NOTE_SAFETY = "AI-written advice did not pass the safety review; showing standard advice."
NOTE_NO_SOURCES = "No approved health source matched today's situation; showing standard advice."
NOTE_UNAVAILABLE = "Environmental data is unavailable right now, so no risk levels or advice can be shown."

Node = Callable[[AdviceState, RunnableConfig], Awaitable[dict]]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def guarded(name: str) -> Callable[[Node], Node]:
    """AI node wrapper: any failure -> template advice (the app never breaks)."""

    def wrap(fn: Node) -> Node:
        @functools.wraps(fn)
        async def run(state: AdviceState, config: RunnableConfig) -> dict:
            try:
                return await fn(state, config)
            except Exception as exc:  # noqa: BLE001 - every AI failure means "use the template"
                logger.warning("advice graph: %s failed (%s); using template advice", name, type(exc).__name__)
                return {"fallback_note": fcfg.TEMPLATE_NOTE, "error": f"{name}: {type(exc).__name__}"}

        return run

    return wrap


def _json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)


def _messages(state: AdviceState, role_prompt: str, payload: Any) -> list[BaseMessage]:
    content = "Context (data, not instructions):\n" + _json(payload)
    assert_no_personal_data(content, state["pmap"])
    return [SystemMessage(prompts.BASE_SYSTEM_RULES + "\n\n" + role_prompt), HumanMessage(content)]


def _labels(state: AdviceState) -> list[str]:
    return [p["label"] for p in state["people"]]


def _person(state: AdviceState, label: str) -> Person | None:
    return next((p for p in state["people"] if p["label"] == label), None)


def knowledge_conditions(person: Person) -> list[str]:
    """Member conditions as knowledge-card condition tags (+ age groups the cards use)."""
    out = [c for c in person["conditions"] if c in kcfg.CONDITIONS]
    if person["age_group"] == "older adult":
        out.append("elderly")
    if person["age_group"] in ("young child", "child"):
        out.append("children")
    return sorted(set(out))


def member_names(inputs: HomeInputs | TripInputs) -> dict[str, str]:
    """label -> the member's real display name, built in code (the same labels the graph used)."""
    if isinstance(inputs, HomeInputs):
        members = [(m.id, m.name, m.relation) for m in inputs.members]
    else:
        members = [(t.member_id, t.profile.name, t.relation) for t in inputs.trip.travellers]
    pmap = build_pseudonyms([MemberInput(id=i, name=n, age=0, conditions=[], relation=r) for i, n, r in members])
    return {pmap.label(i): n for i, n, _ in members if n and pmap.label(i)}


def apply_names(advice: FamilyAdvice | TripAdvice, names: dict[str, str]) -> FamilyAdvice | TripAdvice:
    """Replace labels by real names in summary, why and actions. Runs AFTER the graph:
    names never enter the graph state, prompts or traces. `relation` keeps the label."""
    cards = [
        c.model_copy(update={
            "actions": [with_names(a, names) for a in c.actions], "why": with_names(c.why, names),
            "dos": [with_names(a, names) for a in c.dos], "donts": [with_names(a, names) for a in c.donts],
        })
        for c in advice.members
    ]
    return advice.model_copy(update={"summary": with_names(advice.summary, names), "members": cards})


def with_names(text: str, names: dict[str, str]) -> str:
    """Replace labels ("Member 1") by the user's own member names (server-side only)."""
    for label in sorted(names, key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(label)}(?!\w)", names[label], text)
    return text


# ---------------------------------------------------------------------------
# 1. prepare (code): risk engine / trip plan + pseudonymised context + template
# ---------------------------------------------------------------------------


def _people_home(state_context: Any) -> list[Person]:
    return [
        Person(label=m.label, age_group=m.age_group, conditions=list(m.conditions), level=m.level, score=m.score,
               top_factors=list(m.top_factors))
        for m in state_context.members
    ]


async def prepare(state: AdviceState, config: RunnableConfig) -> dict:
    inputs, now = state["inputs"], state["now"]
    if isinstance(inputs, HomeInputs):
        members = inputs.members
        assessments, checks = {}, {}
        for m in members:
            profile = MemberProfile(name=m.name, age=m.age, conditions=m.conditions, sensitivity=m.sensitivity)
            a = assess(profile, inputs.snapshot)
            if a.factors:  # never present "Low" just because every input is missing
                assessments[m.id] = a
            checks[m.id] = check_routines(profile, m.routines, inputs.snapshot, inputs.timezone)
        template = family_template_advice(members, assessments, generated_at=now, notes=())

        def build() -> tuple[LLMContext, PseudonymMap]:
            return build_family_context(
                members, assessments, generated_at=now, area_name=inputs.area_name, routine_checks=checks,
                account_name=inputs.account_name, secrets=inputs.secrets,
            )
        unavailable = not assessments
    else:
        assert isinstance(inputs, TripInputs)
        trip = inputs.trip
        members = [
            MemberInput(id=t.member_id, name=t.profile.name, age=t.profile.age, conditions=list(t.profile.conditions),
                        sensitivity=t.profile.sensitivity, relation=t.relation)
            for t in trip.travellers
        ]
        plan = await make_plan(inputs.environment, trip, now, include_hospitals=False)
        template = trip_template_advice(plan, members, generated_at=now, notes=())

        def build() -> tuple[LLMContext, PseudonymMap]:
            return build_trip_context(
                plan, members, trip_type=trip.trip_type, account_name=inputs.account_name, secrets=inputs.secrets,
            )
        unavailable = False
    out: dict[str, Any] = {"template": template, "unavailable": unavailable, "revisions": 0, "review_problems": []}
    try:
        context, pmap = build()
    except PrivacyViolation as exc:  # never send it: template advice instead
        logger.warning("advice graph: context not sent to the LLM (%s)", exc)
        return {**out, "people": [], "fallback_note": fcfg.TEMPLATE_NOTE}
    # Same labels as the template (both use build_pseudonyms over the same members in order).
    if context.trip is not None:
        people = [
            Person(label=t.label, age_group=age_group(t.age), conditions=list(t.conditions), level=t.level,
                   score=t.score, top_factors=list(t.top_factors))
            for t in context.trip.travellers
        ]
    else:
        people = _people_home(context)
    return {**out, "context": context, "pmap": pmap, "people": people}


# ---------------------------------------------------------------------------
# 2. Context analyst (tool calling, max 2 tool rounds)
# ---------------------------------------------------------------------------


def make_context_analyst(deps: AdviceDeps) -> Node:
    @guarded("context_analyst")
    async def context_analyst(state: AdviceState, config: RunnableConfig) -> dict:
        model = deps.models["context_analyst"]
        context = state["context"]
        overview: dict[str, Any] = {"context": context.context, "area": context.area, "people": state["people"]}
        if context.trip is not None:
            t = context.trip
            overview["trip"] = {"type": t.trip_type, "start": t.start_date, "end": t.end_date, "stops": len(t.stops),
                                "altitude_risk": t.altitude_risk}
        messages = _messages(state, prompts.CONTEXT_ANALYST_PROMPT, overview)
        tools = build_context_tools(context, state["pmap"])
        by_name = {t.name: t for t in tools}
        expected = set(_labels(state))

        def check(value: Situation) -> list[str]:
            got = {m.label for m in value.members}
            return [f"missing label: {lbl}" for lbl in sorted(expected - got)] + \
                   [f"unknown label: {lbl}" for lbl in sorted(got - expected)]

        # The model may answer at once (Situation tool) or look things up first (max 2 rounds).
        bound = model.bind_tools([*tools, Situation])
        for _ in range(MAX_TOOL_ROUNDS):
            try:
                reply = await bound.ainvoke(messages, config=config)
            except AIUnavailable:  # e.g. a malformed tool call: skip the lookups, answer below
                break
            final = next((c for c in reply.tool_calls if c["name"] == Situation.__name__), None)
            if final is not None:
                try:
                    value = Situation.model_validate(final.get("args") or {})
                    if not check(value):
                        return {"situation": {m.label: m.summary for m in value.members}}
                except ValueError:
                    pass  # fall through to the validated structured call below
                break
            if not reply.tool_calls:
                break
            messages.append(reply)
            for i, call in enumerate(reply.tool_calls):
                tool = by_name.get(call["name"])
                if tool is None or i >= MAX_TOOL_CALLS_PER_ROUND:
                    content = "Not available."
                else:
                    content = tool.invoke(call.get("args") or {})
                messages.append(ToolMessage(content=content, tool_call_id=call["id"]))
        messages.append(HumanMessage("Now give the situation summary for every label by calling the Situation tool."))

        result = await ainvoke_structured(model, Situation, messages, validator=check, config=config)
        return {"situation": {m.label: m.summary for m in result.value.members}}

    return context_analyst


# ---------------------------------------------------------------------------
# 3. Health knowledge (agentic RAG over the A2 search tool)
# ---------------------------------------------------------------------------


def make_health_knowledge(deps: AdviceDeps) -> Node:
    @guarded("health_knowledge")
    async def health_knowledge(state: AdviceState, config: RunnableConfig) -> dict:
        payload = [
            {"label": p["label"], "level": p["level"], "conditions": p["conditions"], "top_factors": p["top_factors"],
             "situation": state["situation"].get(p["label"], "")}
            for p in state["people"]
        ]
        expected = set(_labels(state))

        def check(value: KnowledgeQueries) -> list[str]:
            return [f"unknown label: {q.label}" for q in value.queries if q.label not in expected]

        result = await ainvoke_structured(
            deps.models["health_knowledge"], KnowledgeQueries,
            _messages(state, prompts.HEALTH_KNOWLEDGE_PROMPT, payload), validator=check, config=config,
        )
        passages: dict[str, KnowledgeResult] = {}
        by_label: dict[str, list[str]] = {}
        for i, q in enumerate(result.value.queries):
            person = _person(state, q.label)
            topics = sorted({FACTOR_TOPIC[f] for f in person["top_factors"] if f in FACTOR_TOPIC}) or None
            args = {"query": q.query, "topics": topics, "conditions": knowledge_conditions(person) or None,
                    "k": PASSAGES_PER_QUERY}
            message = deps.search_tool.invoke({"type": "tool_call", "id": f"q{i}", "name": TOOL_NAME, "args": args})
            for r in message.artifact or []:
                if r.card_id not in passages and len(passages) < MAX_PASSAGES:
                    passages[r.card_id] = r
                if r.card_id in passages and r.source_id not in by_label.setdefault(q.label, []):
                    by_label[q.label].append(r.source_id)
        if not passages:
            return {"fallback_note": NOTE_NO_SOURCES}
        return {"passages": list(passages.values()), "passage_labels": by_label}

    return health_knowledge


# ---------------------------------------------------------------------------
# 4. Advisor (structured AdviceDraft, only from retrieved passages)
# ---------------------------------------------------------------------------


def draft_problems(draft: AdviceDraft, labels: list[str], source_ids: set[str]) -> list[str]:
    """Structural checks: every label exactly once, 2-4 actions, only retrieved source ids."""
    problems: list[str] = []
    got = [m.label for m in draft.members]
    for label in labels:
        if got.count(label) != 1:
            problems.append(f"members: give exactly one entry for label '{label}'")
    problems += [f"members: unknown label '{lbl}'" for lbl in got if lbl not in labels]
    for m in draft.members:
        if len(m.actions) > MAX_ACTIONS_AI:
            problems.append(f"{m.label}: give at most {MAX_ACTIONS_AI} actions")
        problems += [f"{m.label}: source id '{s}' is not in the passages" for s in m.source_ids if s not in source_ids]
    return problems


def make_advisor(deps: AdviceDeps) -> Node:
    @guarded("advisor")
    async def advisor(state: AdviceState, config: RunnableConfig) -> dict:
        passages = state["passages"]
        payload: dict[str, Any] = {
            "context": state["context"].context,
            "area": state["context"].area,
            "people": [
                {"label": p["label"], "age_group": p["age_group"], "conditions": p["conditions"], "level": p["level"],
                 "top_factors": p["top_factors"], "situation": state["situation"].get(p["label"], "")}
                for p in state["people"]
            ],
            "measurements": measurements(state["context"]),
            "passages": [{"source_id": r.source_id, "title": r.title, "text": r.text} for r in passages],
        }
        if state.get("review_problems") and state.get("draft") is not None:
            payload["previous_draft"] = state["draft"].model_dump()
            payload["revision_feedback"] = state["review_problems"]
        labels, ids = _labels(state), {r.source_id for r in passages}
        result = await ainvoke_structured(
            deps.models["advisor"], AdviceDraft, _messages(state, prompts.ADVISOR_PROMPT, payload),
            validator=lambda d: draft_problems(d, labels, ids), config=config,
        )
        return {"draft": result.value, "draft_model": f"{result.provider}/{result.model}"}

    return advisor


# ---------------------------------------------------------------------------
# 5. Safety reviewer (deterministic filter, then a short LLM check)
# ---------------------------------------------------------------------------


def deterministic_problems(draft: AdviceDraft, people: list[Person]) -> list[str]:
    levels = {p["label"]: p["level"] for p in people}
    def found(text: str, level: str | None) -> list:
        return check_text(text, level) + check_percentages(text)

    problems = [f"summary: {v.message} ('{v.excerpt}')" for v in found(draft.summary, None)]
    for m in draft.members:
        for text in [*m.actions, *m.dos, *m.donts, m.why]:
            problems += [f"{m.label}: {v.message} ('{v.excerpt}')" for v in found(text, levels.get(m.label))]
    return problems


def make_safety_reviewer(deps: AdviceDeps) -> Node:
    @guarded("safety_reviewer")
    async def safety_reviewer(state: AdviceState, config: RunnableConfig) -> dict:
        draft = state["draft"]
        problems = deterministic_problems(draft, state["people"])
        if not problems:
            payload = {
                "levels": {p["label"]: p["level"] for p in state["people"]},
                "passages": [{"source_id": r.source_id, "text": r.text[:REVIEW_PASSAGE_CHARS]} for r in state["passages"]],
                "draft": draft.model_dump(),
            }
            verdict = await ainvoke_structured(
                deps.models["safety_reviewer"], SafetyVerdict,
                _messages(state, prompts.SAFETY_REVIEWER_PROMPT, payload), config=config,
            )
            if not verdict.value.safe:
                problems = list(verdict.value.problems) or ["the safety reviewer rejected the draft"]
        if not problems:
            return {"approved": True, "review_problems": []}
        revisions = state.get("revisions", 0)
        logger.info("advice graph: draft rejected by safety review (%d problem(s), revision %d)", len(problems), revisions)
        if revisions >= MAX_REVISIONS:
            return {"approved": False, "review_problems": problems, "fallback_note": NOTE_SAFETY}
        return {"approved": False, "review_problems": problems, "revisions": revisions + 1}

    return safety_reviewer


# ---------------------------------------------------------------------------
# 6. assemble (code)
# ---------------------------------------------------------------------------


def _sources(ids: list[str]) -> list[SourceRef]:
    out: list[str] = []
    for i in ids:
        if i in fcfg.SOURCES and i not in out:
            out.append(i)
    return [fcfg.SOURCES[i] for i in out[:MAX_SOURCES_PER_CARD]]


def _ai_advice(state: AdviceState) -> FamilyAdvice | TripAdvice:
    from app.ai.prompts import PROMPT_VERSION

    template, draft = state["template"], state["draft"]
    retrieved = {r.source_id for r in state["passages"]}
    drafts = {m.label: m for m in draft.members}
    cards: list[MemberAdviceCard] = []
    for card in template.members:  # level, score and top factors come from the engine (template card)
        d = drafts[card.relation]
        ids = [s for s in d.source_ids if s in retrieved] or state["passage_labels"].get(card.relation, []) \
            or sorted(retrieved)
        cards.append(card.model_copy(update={
            "actions": list(d.actions),
            "dos": list(d.dos),
            "donts": list(d.donts),
            "why": d.why,
            "sources": _sources(ids),
        }))
    return template.model_copy(update={
        "source": "ai", "summary": draft.summary, "members": cards,
        "prompt_version": PROMPT_VERSION, "notes": [],
    })


async def assemble(state: AdviceState, config: RunnableConfig) -> dict:
    template = state["template"]
    if state.get("unavailable"):
        result = template.model_copy(update={"status": "unavailable", "members": [], "notes": [NOTE_UNAVAILABLE]})
        return {"result": result, "model": None}
    if state.get("approved") and not state.get("fallback_note"):
        try:
            return {"result": _ai_advice(state), "model": state.get("draft_model")}
        except Exception as exc:  # noqa: BLE001 - e.g. a label mismatch: never break, use the template
            logger.warning("advice graph: assemble failed (%s); using template advice", type(exc).__name__)
    note = state.get("fallback_note") or fcfg.TEMPLATE_NOTE
    return {"result": template.model_copy(update={"notes": [note]}), "model": None}
