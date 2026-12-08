"""GET /advice/today with the fake model (real Supabase session, rolled back; no live LLM)."""

import pytest

from app.ai.knowledge.tool import build_search_tool
from app.ai.llm.fake import FakeChatModel, fake_resilient, tool_call
from app.api.advice import get_ai_toolkit
from app.services.advice import AIToolkit
from main import app
from tests.integration.conftest import new_user
from tests.unit.ai.knowledge.helpers import test_retriever

pytestmark = pytest.mark.integration

SCRIPTS = {
    "context_analyst": [tool_call("Situation", {"members": [
        {"label": "Member 1", "summary": "Very poor air today; asthma raises sensitivity to smog."}]})],
    "health_knowledge": [tool_call("KnowledgeQueries", {"queries": [
        {"label": "Member 1", "query": "smog asthma inhaler AQI"}]})],
    "advisor": [tool_call("AdviceDraft", {
        "summary": "Air quality is very poor today, so Member 1 should keep outdoor time short.",
        "members": [{"label": "Member 1",
                     "actions": ["Keep your inhaler close and use it as prescribed.", "Move exercise indoors today."],
                     "why": "Asthma raises sensitivity to smog, and the air is very poor today.",
                     "source_ids": ["who_heat"]}]})],
    "safety_reviewer": [tool_call("SafetyVerdict", {"safe": True, "problems": []})],
}


def test_advice_today_generates_caches_and_takes_feedback(client, tmp_path):
    retriever = test_retriever(tmp_path / "index", min_score=0.1)
    fakes = {role: fake_resilient(("groq", FakeChatModel(script)), max_retries=0) for role, script in SCRIPTS.items()}
    app.dependency_overrides[get_ai_toolkit] = lambda: AIToolkit(
        model_for=lambda role: fakes[role], search_tool_factory=lambda: build_search_tool(lambda: retriever))

    _, h = new_user(client)
    assert client.get("/advice/today", headers=h).status_code == 409  # no home location
    client.patch("/me", headers=h, json={"home_lat": 28.61, "home_lon": 77.21, "timezone": "Asia/Kolkata"})
    assert client.get("/advice/today", headers=h).status_code == 404  # no members yet
    mid = client.post("/members", headers=h, json={"name": "Priya", "age": 34, "conditions": ["asthma"]}).json()["id"]

    r = client.get("/advice/today", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "ai" and body["status"] == "ready" and body["id"]
    assert "Priya" in body["summary"] and "Member 1" not in body["summary"]  # label mapped back to the name
    assert "not medical advice" in body["disclaimer"]
    (card,) = body["members"]
    risk = client.get("/family/risk", headers=h).json()["members"][0]
    assert card["member_id"] == mid and (card["level"], card["score"]) == (risk["level"], risk["score"])
    assert card["sources"] and all(s["publisher"] for s in card["sources"])

    # cached: same advice, no new LLM call
    again = client.get("/advice/today", headers=h).json()
    assert again["id"] == body["id"] and all(f.providers[0].base.remaining == 0 for f in fakes.values())

    assert client.post(f"/advice/{body['id']}/feedback", headers=h, json={"useful": True}).status_code == 204
    _, other = new_user(client)
    assert client.post(f"/advice/{body['id']}/feedback", headers=other, json={"useful": False}).status_code == 404

    exported = client.get("/me/export", headers=h).json()["advice"]
    assert [a["id"] for a in exported] == [body["id"]] and exported[0]["useful"] is True
