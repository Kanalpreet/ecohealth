"""GET /advice/today with the fake model through the Phase 2 agents (real Supabase session,
rolled back; no live LLM)."""

import pytest
from langchain_core.messages import AIMessage

from app.ai.knowledge.hybrid import HybridRetriever
from app.ai.llm.fake import FakeChatModel, fake_resilient, tool_call
from app.api.advice import get_ai_toolkit
from app.services.advice import AIToolkit
from main import app
from tests.integration.conftest import new_user
from tests.unit.ai.knowledge.helpers import test_retriever

pytestmark = pytest.mark.integration

LABELS = ["Account holder", "Member 2"]  # the self member (created at registration), then Priya


def _card(label: str) -> dict:
    return {"label": label,
            "actions": ["Keep your inhaler close and use it as prescribed.", "Move exercise indoors today."],
            "dos": ["Keep windows closed.", "Check the AQI before going out."],
            "donts": ["Avoid outdoor exercise today."],
            "why": "The air is very poor today.", "source_ids": []}


# One fake per agent role, scripted in call order (no gaps -> no Supervisor check call).
SCRIPTS = {
    "supervisor": [tool_call("SupervisorPlan", {"reasoning": "Daily advice on a smog day.", "steps": [
        {"agent": "environment", "why": "check the air now"},
        {"agent": "activity_planner", "why": "best hours for everyone"},
        {"agent": "research", "why": "guidance for asthma and smog"}]})],
    # Environment and Activity Planner stop by themselves once their tools covered the task.
    "environment": [AIMessage(content="", tool_calls=[
        {"name": "get_current_conditions", "args": {}, "id": "call_env1"},
        {"name": "get_hourly_forecast", "args": {"hours": 12}, "id": "call_env2"}])],
    "activity_planner": [
        AIMessage(content="", tool_calls=[
            {"name": "find_safe_hours", "args": {"label": label}, "id": f"call_{i}"} for i, label in enumerate(LABELS)]),
    ],
    "research": [tool_call("search_health_knowledge", {"query": "smog asthma inhaler AQI"}),
                 AIMessage(content="who_heat supports the smog advice.")],
    "advisor": [tool_call("AdviceDraft", {
        "summary": "Air quality is very poor today, so Member 2 should keep outdoor time short.",
        "members": [_card(label) for label in LABELS]})],
    "verifier": [tool_call("Verdict", {"safe": True, "grounded": True, "problems": [], "missing_data": []})],
    "travel": [],  # not used for daily advice
}


def test_advice_today_generates_caches_and_takes_feedback(client, tmp_path):
    hybrid = HybridRetriever(test_retriever(tmp_path / "index", min_score=0.1))
    fakes = {role: fake_resilient(("groq", FakeChatModel(script)), max_retries=0) for role, script in SCRIPTS.items()}
    app.dependency_overrides[get_ai_toolkit] = lambda: AIToolkit(
        model_for=lambda role: fakes[role], retriever_factory=lambda: hybrid)

    _, h = new_user(client)
    assert client.get("/advice/today", headers=h).status_code == 409  # no home location
    client.patch("/me", headers=h, json={"home_lat": 28.61, "home_lon": 77.21, "timezone": "Asia/Kolkata"})
    mid = client.post("/members", headers=h, json={"name": "Priya", "age": 34, "conditions": ["asthma"]}).json()["id"]

    r = client.get("/advice/today", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "ai" and body["status"] == "ready" and body["id"]
    assert "Priya" in body["summary"] and "Member 2" not in body["summary"]  # label mapped back to the name
    assert "not medical advice" in body["disclaimer"]
    assert len(body["members"]) == 2 and body["run_id"] and body["explanation"]["sources"]
    card = next(c for c in body["members"] if c["member_id"] == mid)
    risk = next(m for m in client.get("/family/risk", headers=h).json()["members"] if m["member_id"] == mid)
    assert card["member_id"] == mid and (card["level"], card["score"]) == (risk["level"], risk["score"])
    assert card["sources"] and all(s["publisher"] for s in card["sources"])
    run = client.get(f"/agent/runs/{body['run_id']}", headers=h).json()
    assert run["status"] == "done" and run["plan"]["steps"] and run["events"][-1]["type"] == "final"
    assert any("Priya" in e["title"] for e in run["events"])  # labels shown as names to the owner

    # cached: same advice, no new LLM call
    again = client.get("/advice/today", headers=h).json()
    assert again["id"] == body["id"] and all(f.providers[0].base.remaining == 0 for f in fakes.values())

    assert client.post(f"/advice/{body['id']}/feedback", headers=h, json={"useful": True}).status_code == 204
    _, other = new_user(client)
    assert client.post(f"/advice/{body['id']}/feedback", headers=other, json={"useful": False}).status_code == 404

    exported = client.get("/me/export", headers=h).json()["advice"]
    assert [a["id"] for a in exported] == [body["id"]] and exported[0]["useful"] is True
