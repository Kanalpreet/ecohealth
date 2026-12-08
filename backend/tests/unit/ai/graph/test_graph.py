"""Advice graph with FakeChatModel: happy path, revise loop, fallbacks, levels and sources."""

import asyncio
import uuid
from datetime import UTC, datetime

import pytest

from app.ai import fallback_config as fcfg
from app.ai.graph import AdviceDeps, HomeInputs, MemberInput, TripInputs, run_advice
from app.ai.graph.nodes import MAX_REVISIONS, NOTE_NO_SOURCES, NOTE_SAFETY, with_names
from app.ai.knowledge.tool import build_search_tool
from app.ai.llm.fake import FakeChatModel, FakeHTTPError, fake_resilient, tool_call
from app.ai.prompts import PROMPT_VERSION
from app.services.risk import MemberProfile, assess
from tests.unit.ai.knowledge.helpers import test_retriever
from tests.unit.risk.helpers import make_snapshot
from tests.unit.travel.helpers import leh_trip
from tests.unit.travel.test_plan import LEH_ENVS

pytestmark = pytest.mark.unit

NOW = datetime(2026, 11, 29, 6, 0, tzinfo=UTC)
PRIYA = MemberInput(uuid.UUID(int=11), "Priya", 34, ["asthma"])
PAPA = MemberInput(uuid.UUID(int=12), "Papa", 68, ["heart_disease"])
SMOG = make_snapshot(pm25=180.0, pm10=260.0, temperature=24.0, rh=40, uv=2.0)

SITUATION = tool_call("Situation", {"members": [
    {"label": "Member 1", "summary": "Very poor air today; asthma raises sensitivity to smog."},
    {"label": "Member 2", "summary": "Very poor air today; heart disease raises sensitivity to smog."},
]})
QUERIES = tool_call("KnowledgeQueries", {"queries": [{"label": "Member 1", "query": "smog asthma inhaler AQI"}]})
SAFE = tool_call("SafetyVerdict", {"safe": True, "problems": []})


def draft(action="Keep your inhaler close and use it as prescribed.", source_ids=("who_heat",), extra_sources=()):
    return tool_call("AdviceDraft", {
        "summary": "Air quality is very poor today. Member 1 and Member 2 should keep outdoor time short.",
        "members": [
            {"label": "Member 1", "actions": [action, "Move exercise indoors today."],
             "dos": ["Move exercise indoors today.", "Keep windows closed."], "donts": ["Avoid hard outdoor exercise."],
             "why": "Asthma raises sensitivity to smog, and the level today is Very High.",
             "source_ids": [*source_ids, *extra_sources]},
            {"label": "Member 2", "actions": ["Stay indoors in the most polluted hours.", "Keep windows closed."],
             "dos": ["Stay indoors in the most polluted hours.", "Keep windows closed."], "donts": ["Avoid long walks outside."],
             "why": "Smog days are hard on the heart.", "source_ids": list(source_ids)},
        ],
    })


def models(analyst=None, knowledge=None, advisor=None, safety=None):
    def fake(script):
        return fake_resilient(("groq", FakeChatModel(script)), max_retries=0)

    return {
        "context_analyst": fake(analyst if analyst is not None else [SITUATION]),
        "health_knowledge": fake(knowledge if knowledge is not None else [QUERIES]),
        "advisor": fake(advisor if advisor is not None else [draft()]),
        "safety_reviewer": fake(safety if safety is not None else [SAFE]),
    }


@pytest.fixture
def search_tool(tmp_path):
    retriever = test_retriever(tmp_path / "index", min_score=0.1)
    return build_search_tool(lambda: retriever)


def home(**kw):
    return HomeInputs(members=[PRIYA, PAPA], snapshot=kw.get("snapshot", SMOG), timezone="Asia/Kolkata")


def run(inputs, deps):
    return asyncio.run(run_advice(inputs, deps, now=NOW))


def engine_levels():
    return {m.id: assess(MemberProfile(name=m.name, age=m.age, conditions=m.conditions), SMOG) for m in (PRIYA, PAPA)}


def test_happy_path_ai_advice_with_engine_levels_and_names(search_tool):
    m = models(analyst=[tool_call("get_member_risk", {"label": "Member 1"}), "ok", SITUATION])
    result = run(home(), AdviceDeps(models=m, search_tool=search_tool))
    advice = result.advice
    assert advice.source == "ai" and advice.status == "ready" and advice.prompt_version == PROMPT_VERSION
    assert advice.disclaimer == fcfg.DISCLAIMER and advice.notes == []
    assert "Priya and Papa" in advice.summary and "Member 1" not in advice.summary  # labels mapped back
    levels = engine_levels()
    for card, member in zip(advice.members, (PRIYA, PAPA)):
        assert card.member_id == member.id
        assert (card.level, card.score, card.top_factors) == (
            levels[member.id].level, levels[member.id].score, levels[member.id].top_factors)
    assert result.model == "groq/fake-groq" and result.revisions == 0
    # the analyst's tool round sent the member's risk details back as a ToolMessage
    analyst_calls = m["context_analyst"].providers[0].base.calls
    tool_msgs = [msg.content for msg in analyst_calls[1] if msg.type == "tool"]
    assert tool_msgs and "top_factors" in tool_msgs[0] and "contributions_pct" not in tool_msgs[0]


def test_llm_never_sees_names_or_ids(search_tool):
    m = models()
    run(home(), AdviceDeps(models=m, search_tool=search_tool))
    for role in m.values():
        for call in role.providers[0].base.calls:
            text = " ".join(str(msg.content) for msg in call)
            assert "Priya" not in text and "Papa" not in text and str(PRIYA.id) not in text


def test_levels_are_never_changed_by_agents(search_tool):
    # The draft claims "Low": the safety filter rejects it every time -> template, engine levels.
    lying = tool_call("AdviceDraft", {
        "summary": "Nothing to worry about today.",
        "members": [
            {"label": "Member 1", "actions": ["Go out as usual.", "Enjoy the day."],
             "dos": ["Go out as usual.", "Enjoy the day."], "donts": ["Don't worry today."], "why": "The risk level is Low today.",
             "source_ids": []},
            {"label": "Member 2", "actions": ["Go out as usual.", "Enjoy the day."],
             "dos": ["Go out as usual.", "Enjoy the day."], "donts": ["Don't worry today."], "why": "The risk level is Low today.",
             "source_ids": []},
        ],
    })
    result = run(home(), AdviceDeps(models=models(advisor=[lying] * (MAX_REVISIONS + 1)), search_tool=search_tool))
    levels = engine_levels()
    assert result.advice.source == "template" and result.advice.notes == [NOTE_SAFETY]
    assert [c.level for c in result.advice.members] == [levels[PRIYA.id].level, levels[PAPA.id].level]


def test_revise_loop_then_approved(search_tool):
    unsafe = draft(action="Take 2 puffs of your inhaler every 4 hours.")
    m = models(advisor=[unsafe, draft()])
    result = run(home(), AdviceDeps(models=m, search_tool=search_tool))
    assert result.advice.source == "ai" and result.revisions == 1
    second_call = m["advisor"].providers[0].base.calls[1]
    assert "revision_feedback" in second_call[-1].content and "previous_draft" in second_call[-1].content


def test_llm_reviewer_rejection_also_triggers_revision(search_tool):
    reject = tool_call("SafetyVerdict", {"safe": False, "problems": ["too alarming"]})
    result = run(home(), AdviceDeps(models=models(advisor=[draft(), draft()], safety=[reject, SAFE]),
                                    search_tool=search_tool))
    assert result.advice.source == "ai" and result.revisions == 1


def test_still_unsafe_after_max_revisions_gives_template(search_tool):
    unsafe = draft(action="Take 2 puffs of your inhaler every 4 hours.")
    m = models(advisor=[unsafe] * (MAX_REVISIONS + 1))
    result = run(home(), AdviceDeps(models=m, search_tool=search_tool))
    assert result.advice.source == "template" and result.advice.notes == [NOTE_SAFETY]
    assert len(m["advisor"].providers[0].base.calls) == MAX_REVISIONS + 1
    assert all("puffs" not in a for c in result.advice.members for a in c.actions)


@pytest.mark.parametrize("role", ["context_analyst", "health_knowledge", "advisor", "safety_reviewer"])
def test_ai_failure_in_any_agent_gives_template(search_tool, role):
    m = models(**{{"context_analyst": "analyst", "health_knowledge": "knowledge", "advisor": "advisor",
                   "safety_reviewer": "safety"}[role]: [FakeHTTPError(500)]})
    result = run(home(), AdviceDeps(models=m, search_tool=search_tool))
    assert result.advice.source == "template" and result.advice.notes == [fcfg.TEMPLATE_NOTE]
    assert result.error and result.error.startswith(role)
    assert result.advice.disclaimer == fcfg.DISCLAIMER and len(result.advice.members) == 2


def test_missing_knowledge_index_gives_template():
    def broken():
        from app.ai.knowledge.errors import KnowledgeIndexMissing
        raise KnowledgeIndexMissing("no index")

    result = run(home(), AdviceDeps(models=models(), search_tool=build_search_tool(broken)))
    assert result.advice.source == "template" and result.error.startswith("health_knowledge")


def test_no_retrieved_passages_gives_template(tmp_path):
    strict = test_retriever(tmp_path / "index", min_score=0.99)
    result = run(home(), AdviceDeps(models=models(), search_tool=build_search_tool(lambda: strict)))
    assert result.advice.source == "template" and result.advice.notes == [NOTE_NO_SOURCES]


def test_sources_come_only_from_retrieval(search_tool):
    # who_aqg_2021 is an approved source but was NOT retrieved: the validator rejects it,
    # the retry still cites it -> the provider is given up -> template.
    bad = draft(extra_sources=("who_aqg_2021",))
    result = run(home(), AdviceDeps(models=models(advisor=[bad, bad]), search_tool=search_tool))
    assert result.advice.source == "template"
    # a valid draft: every card's sources are retrieved ones
    ok = run(home(), AdviceDeps(models=models(), search_tool=search_tool)).advice
    assert ok.source == "ai"
    assert all(s == fcfg.SOURCES["who_heat"] for c in ok.members for s in c.sources) and ok.members[0].sources


def test_ai_off_gives_template_with_skip_note(search_tool):
    result = run(home(), AdviceDeps(models=None, skip_note="Daily AI advice limit reached; showing standard advice."))
    assert result.advice.source == "template" and result.advice.notes == ["Daily AI advice limit reached; showing standard advice."]
    assert result.tokens["total"] == 0


def test_environment_down_gives_unavailable():
    empty = make_snapshot(weather=False, air=False)
    result = run(home(snapshot=empty), AdviceDeps(models=models(), search_tool=None))
    assert result.advice.status == "unavailable" and result.advice.members == []


def test_trip_advice_uses_plan_levels(search_tool, monkeypatch):
    from app.services.travel import plan as plan_module

    async def fake_gather(env, trip_, now, include_hospitals=True):
        return LEH_ENVS

    monkeypatch.setattr(plan_module, "gather_environment", fake_gather)
    situation = tool_call("Situation", {"members": [
        {"label": "Member 1", "summary": "High altitude and cold nights; heart disease."},
        {"label": "Member 2", "summary": "High altitude and cold nights; asthma."},
    ]})
    queries = tool_call("KnowledgeQueries", {"queries": [{"label": "Member 2", "query": "smog asthma inhaler AQI"}]})
    trip = leh_trip()
    result = run(TripInputs(trip=trip, environment=object()),
                 AdviceDeps(models=models(analyst=[situation], knowledge=[queries]), search_tool=search_tool))
    advice = result.advice
    assert advice.trip_id == trip.trip_id and advice.plan_version
    assert [c.level for c in advice.members] == ["Dangerous", "Very High"]  # engine 1.2.0 calibration


def test_microseconds_in_now_do_not_block_ai(search_tool):
    # Regression: "06:00:30.123456" looked like a precise coordinate to the privacy check.
    result = asyncio.run(run_advice(home(), AdviceDeps(models=models(), search_tool=search_tool),
                                    now=NOW.replace(second=30, microsecond=123456)))
    assert result.advice.source == "ai"


def test_privacy_violation_in_context_gives_template(search_tool):
    inputs = home()
    inputs.secrets = ["very poor"]  # pretend a secret value appears in the context
    result = run(inputs, AdviceDeps(models=models(), search_tool=search_tool))
    assert result.advice.source == "template" and len(result.advice.members) == 2


def test_names_are_mapped_after_the_graph_and_never_sent(search_tool):
    m = models()
    advice = run(home(), AdviceDeps(models=m, search_tool=search_tool)).advice
    texts = [advice.summary] + [t for c in advice.members for t in (c.why, *c.actions)]
    assert "Priya" in advice.summary and not any("Member 1" in t or "Member 2" in t for t in texts)
    assert [c.relation for c in advice.members] == ["Member 1", "Member 2"]  # relation keeps the label
    sent = " ".join(str(msg.content) for role in m.values() for call in role.providers[0].base.calls for msg in call)
    assert "Priya" not in sent and "Papa" not in sent


def test_advisor_gets_measurements_and_percent_shares_are_rejected(search_tool):
    shares = draft(action="Air quality is very poor (93.2%), so stay indoors.")
    m = models(advisor=[shares, draft()])
    result = run(home(), AdviceDeps(models=m, search_tool=search_tool))
    assert result.advice.source == "ai" and result.revisions == 1
    first, second = m["advisor"].providers[0].base.calls[:2]
    assert '"measurements":{"aqi":' in first[-1].content
    assert "percent_as_measurement" in second[-1].content or "percentages" in second[-1].content


def test_with_names_does_not_touch_longer_labels():
    assert with_names("Member 1 and Member 10", {"Member 1": "Priya", "Member 10": "Ravi"}) == "Priya and Ravi"
