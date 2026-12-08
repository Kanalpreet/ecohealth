"""Demo: one real Phase 2 agent run (Supervisor + specialists) for today's advice.

Run from the repository root (needs GROQ_API_KEY and DATABASE_URL in backend/.env, and
the knowledge index from scripts/build_knowledge_index.py):

    backend\\.venv\\Scripts\\python.exe scripts\\advice_demo.py

SYNTHETIC people only: a throw-away user with two members at a Delhi home location, with LIVE
environmental data (Open-Meteo through the cached environment service).
Everything runs inside one database transaction that is ROLLED BACK at the end (the user,
the advice and the AI usage count are not kept). Names are redacted in the printout.
It starts the run with POST /agent/advice/today, follows it over the SSE stream
(GET /agent/runs/{id}/stream), then prints the plan, the agents used, every tool call, the
tokens of the run, and the advice with its best times.
"""

import json
import logging
import re
import sys
import uuid
from contextlib import ExitStack
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.api.agent import get_session_factory  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.database import create_db_engine, get_db  # noqa: E402
from app.services.agent_runs import shared_session_factory  # noqa: E402
from main import app  # noqa: E402

PASSWORD = "correct-horse-battery-staple"
DAILY = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class _Grab(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


def _redact(text: str) -> str:
    text = re.sub(r"\bPriya\b", "[Member A]", text)
    text = re.sub(r"\bPapa\b", "[Member B]", text)
    text = re.sub(r"\bDemo User\b", "[Account holder]", text)
    return re.sub(r'"(id|member_id)": "[0-9a-f-]{36}"', r'"\1": "<uuid>"', text)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # model text may contain e.g. non-breaking hyphens
    grab = _Grab()
    log = logging.getLogger("app.ai.agents.run")
    log.addHandler(grab)
    log.setLevel(logging.INFO)
    settings = get_settings()
    print(f"Groq key configured: {settings.groq_api_key is not None} "
          f"(writer {settings.groq_model}, other agents {settings.groq_fast_model})")

    engine = create_db_engine(settings.database_url.get_secret_value())
    connection = engine.connect()
    outer = connection.begin()
    db = Session(bind=connection, join_transaction_mode="create_savepoint", autoflush=False)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_session_factory] = lambda: shared_session_factory(db)
    stack = ExitStack()
    try:
        client = stack.enter_context(TestClient(app))  # lifespan: the real cached environment service
        email = f"it-{uuid.uuid4().hex}@example.com"
        client.post("/auth/register", json={"name": "Demo User", "email": email, "password": PASSWORD, "consent": True})
        token = client.post("/auth/login", json={"email": email, "password": PASSWORD}).json()["access_token"]
        h = {"Authorization": f"Bearer {token}"}
        client.patch("/me", headers=h, json={"home_lat": 28.61, "home_lon": 77.21, "timezone": "Asia/Kolkata"})
        priya = client.post("/members", headers=h, json={"name": "Priya", "age": 34, "conditions": ["asthma"]}).json()
        client.post(f"/members/{priya['id']}/routines", headers=h,
                    json={"activity": "morning run", "start_time": "06:30", "days_of_week": DAILY})
        client.post("/members", headers=h, json={"name": "Papa", "age": 68, "conditions": ["heart_disease"]})
        # TestClient runs the background task before returning, so the run is finished here.
        started = client.post("/agent/advice/today", headers=h)
        print(f"POST /agent/advice/today -> {started.status_code} {started.json()}")
        run_id = started.json()["run_id"]
        print("\n=== SSE trace (GET /agent/runs/{id}/stream) ===")
        with client.stream("GET", f"/agent/runs/{run_id}/stream", headers=h) as stream:
            for line in stream.iter_lines():
                if line.startswith("data: "):
                    data = json.loads(line[6:])
                    if "seq" in data:
                        ms = f" ({data['duration_ms']} ms)" if data.get("duration_ms") else ""
                        print(_redact(f"{data['seq']:>2}. [{data['type']}] {data['title']}{ms}"))
                        if data.get("detail") and data["type"] in ("plan", "review", "revise", "error"):
                            print(_redact("      " + data["detail"].replace("\n", "\n      ")))
                    else:
                        print(f"done: {data}")
        run = client.get(f"/agent/runs/{run_id}", headers=h).json()
        tools = [e["detail"].removeprefix("tool: ") for e in run["events"] if e["type"] == "tool_call"]
        print("\n=== Run ===")
        print(f"status: {run['status']}")
        print(_redact(f"plan: {json.dumps(run['plan'], indent=2, ensure_ascii=False)}"))
        print(f"agents used: {', '.join(run['agents_used'])}")
        print(f"tool calls ({len(tools)}): {', '.join(tools)}")
        print(f"tokens (total, all agents): {run['tokens_total']}")
        advice = client.get("/advice/today", headers=h).json()
        print("\n=== GET /advice/today (cached) ===")
        print(_redact(f"source: {advice['source']}, run_id matches: {advice['run_id'] == run_id}"))
        print(_redact(f"summary: {advice['summary']}"))
        for card in advice["members"]:
            print(_redact(f"- {card['relation']} ({card['level']}): best time {card['best_time']}"))
            for action in card["actions"]:
                print(_redact(f"    * {action}"))
        ex = advice["explanation"]
        print(f"explanation: {len(ex['measurements'])} measurements, {len(ex['evidence'])} evidence items, "
              f"sources {[s['id'] for s in ex['sources']]}")
        print(_redact("uncertainty: " + json.dumps(ex["uncertainty"], ensure_ascii=False)))
    finally:
        stack.close()
        db.close()
        outer.rollback()
        connection.close()
        engine.dispose()
        app.dependency_overrides.clear()
    for line in grab.lines:
        print(line)


if __name__ == "__main__":
    main()
