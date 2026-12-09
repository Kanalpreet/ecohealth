"""Demo: the Phase 3 chat assistant (same Supervisor + specialist agents and tools as Phase 2).

Run from the repository root (needs GROQ_API_KEY and DATABASE_URL in backend/.env, and the
knowledge index from scripts/build_knowledge_index.py; TAVILY_API_KEY is optional):

    backend\\.venv\\Scripts\\python.exe scripts\\chat_demo.py

SYNTHETIC people only: a throw-away user at a Delhi home location with a Father (68, heart
disease, morning walk) and a Sister (24, asthma), and a trek to Leh in 10 days, with LIVE
environmental data. Everything runs inside one database transaction that is ROLLED BACK at
the end. Names are redacted in the printout. For each question it posts a chat message
(POST /chat/conversations/{id}/messages), reads the run (GET /agent/runs/{id}) and the reply
(GET /chat/conversations/{id}), and prints the plan, the agents used, the tools, the answer
and the tokens. Optional argument: how many questions to ask (default all), or a list such as "1,3".
"""

import logging
import re
import sys
import time
import uuid
from contextlib import ExitStack
from datetime import date, timedelta
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.api.agent import get_session_factory  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.database import create_db_engine, get_db  # noqa: E402
from app.services.agent_runs import shared_session_factory  # noqa: E402
from main import app  # noqa: E402

PASSWORD = "correct-horse-battery-staple"
DAILY = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
PAUSE_SECONDS = 45  # between questions: stay inside Groq's free-tier tokens-per-minute limit
QUESTIONS = [
    "Can Father go for a walk now?",
    "Why is Sister's risk high today?",
    "What should we carry for a trek to Leh?",
    "Is GRAP in force in Delhi today and should Father skip his walk?",
]


def _redact(text: str) -> str:
    text = re.sub(r"\bPapa\b", "[Father]", text)
    text = re.sub(r"\bPriya\b", "[Sister]", text)
    return re.sub(r"\bDemo User\b", "[Account holder]", text)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.WARNING)
    settings = get_settings()
    print(f"Groq key: {settings.groq_api_key is not None} (chat answer and agents {settings.groq_fast_model}); "
          f"Tavily key: {settings.tavily_api_key is not None}")
    engine = create_db_engine(settings.database_url.get_secret_value())
    connection = engine.connect()
    outer = connection.begin()
    db = Session(bind=connection, join_transaction_mode="create_savepoint", autoflush=False)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_session_factory] = lambda: shared_session_factory(db)
    stack = ExitStack()
    grand_total = 0
    try:
        client = stack.enter_context(TestClient(app))
        email = f"it-{uuid.uuid4().hex}@example.com"
        client.post("/auth/register", json={"name": "Demo User", "email": email, "password": PASSWORD, "consent": True})
        token = client.post("/auth/login", json={"email": email, "password": PASSWORD}).json()["access_token"]
        h = {"Authorization": f"Bearer {token}"}
        client.patch("/me", headers=h, json={"home_lat": 28.61, "home_lon": 77.21, "timezone": "Asia/Kolkata"})
        papa = client.post("/members", headers=h, json={"name": "Papa", "relation": "father", "age": 68,
                                                        "conditions": ["heart_disease"]}).json()
        client.post(f"/members/{papa['id']}/routines", headers=h,
                    json={"activity": "morning walk", "start_time": "06:00", "days_of_week": DAILY})
        priya = client.post("/members", headers=h, json={"name": "Priya", "relation": "sister", "age": 24,
                                                         "conditions": ["asthma"]}).json()
        start = date.today() + timedelta(days=10)
        trip = client.post("/trips", headers=h, json={
            "name": "Ladakh trek", "trip_type": "trek", "start_date": str(start), "end_date": str(start + timedelta(days=5)),
            "member_ids": [papa["id"], priya["id"]],
            "stops": [{"place": "Leh", "lat": 34.15, "lon": 77.58, "arrive_date": str(start),
                       "leave_date": str(start + timedelta(days=5))}]})
        print(f"synthetic trip: {trip.status_code}")
        # a memory item the user approved earlier (preferences / routines only)
        client.post("/memory", headers=h, json={"member_id": papa["id"], "text": "Papa prefers walking in the park"})
        conv = client.post("/chat/conversations", headers=h, json={}).json()
        arg = sys.argv[1] if len(sys.argv) > 1 else ""
        if "," in arg:  # e.g. "1,3": only these questions
            chosen = [(int(n), QUESTIONS[int(n) - 1]) for n in arg.split(",")]
        else:
            chosen = list(enumerate(QUESTIONS[:int(arg) if arg else None], 1))
        for i, question in chosen:
            if (i, question) != chosen[0]:  # ping meanwhile: the pooler drops a transaction that stays idle too long
                for _ in range(PAUSE_SECONDS // 5):
                    time.sleep(5)
                    db.execute(text("SELECT 1"))
            print(f"\n{'=' * 78}\nQ{i}: {question}")
            # TestClient runs the background task before returning: the run is finished here.
            posted = client.post(f"/chat/conversations/{conv['id']}/messages", headers=h, json={"content": question})
            if posted.status_code != 202:
                print(f"  -> {posted.status_code} {posted.text}")
                continue
            run = client.get(f"/agent/runs/{posted.json()['run_id']}", headers=h).json()
            tools = [e["detail"].removeprefix("tool: ") for e in run["events"] if e["type"] == "tool_call"]
            plan = run["plan"] or {}
            print(f"status: {run['status']} | intent: {plan.get('intent')}")
            print(_redact(f"plan: {plan.get('reasoning')}"))
            for step in plan.get("steps", []):
                print(_redact(f"  - {step['agent']}: {step['why']}"))
            print(f"agents used: {', '.join(run['agents_used'])}")
            print(f"tool calls ({len(tools)}): {', '.join(tools) or '-'}")
            for e in run["events"]:  # retries and fallback reasons (error kinds only)
                if e["type"] == "error":
                    print(_redact(f"  ! {e['title']}" + (f" [{e['detail']}]" if e.get("detail") else "")))
            reply = client.get(f"/chat/conversations/{conv['id']}", headers=h).json()["messages"][-1]
            print(_redact(f"answer:\n  {reply['content'].replace(chr(10), chr(10) + '  ')}"))
            print("sources: " + "; ".join(f"{s['publisher']}: {s['title'][:60]}" for s in reply["sources"]))
            if reply["web_sources"]:
                print("web sources: " + "; ".join(w["url"] for w in reply["web_sources"]))
            if reply["calendar_suggestions"]:
                print(_redact(f"calendar suggestions: {reply['calendar_suggestions']}"))
            if reply["memory_suggestions"]:
                print(_redact(f"memory suggestions: {[m['text'] for m in reply['memory_suggestions']]}"))
            print(f"tokens: {run['tokens_total']}")
            grand_total += run["tokens_total"]
        print(f"\nusage: {client.get('/chat/usage', headers=h).json()}")
        print(f"tokens, all questions: {grand_total}")
        cal = client.post("/calendar/ics", headers=h, json={"title": "Walk", "start": "2026-12-10T06:30:00+05:30",
                                                             "end": "2026-12-10T07:15:00+05:30", "note": "Best hour"})
        print(f"POST /calendar/ics -> {cal.status_code} {cal.headers['content-type']}, {len(cal.text)} bytes")
    finally:
        stack.close()
        db.close()
        outer.rollback()
        connection.close()
        engine.dispose()
        app.dependency_overrides.clear()


if __name__ == "__main__":
    main()
