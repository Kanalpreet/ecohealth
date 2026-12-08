"""Demo: one real GET /advice/today through the LangGraph agents (go A3).

Run from the repository root (needs GROQ_API_KEY and DATABASE_URL in backend/.env, and
the knowledge index from scripts/build_knowledge_index.py):

    backend\\.venv\\Scripts\\python.exe scripts\\advice_demo.py

SYNTHETIC data only: a throw-away user with two members on the recorded Delhi snapshot.
Everything runs inside one database transaction that is ROLLED BACK at the end (the user,
the advice and the AI usage count are not kept). Names are redacted in the printout.
The token count per run is printed from the "advice run" log line.
"""

import json
import logging
import re
import sys
import uuid
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.api.risk import get_environment  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.database import create_db_engine, get_db  # noqa: E402
from main import app  # noqa: E402
from tests.integration.conftest import FakeEnvironment, recorded_snapshot  # noqa: E402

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
    return re.sub(r'"(id|member_id)": "[0-9a-f-]{36}"', r'"\1": "<uuid>"', text)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # model text may contain e.g. non-breaking hyphens
    grab = _Grab()
    log = logging.getLogger("app.ai.graph.workflow")
    log.addHandler(grab)
    log.setLevel(logging.INFO)
    settings = get_settings()
    print(f"Groq key configured: {settings.groq_api_key is not None} "
          f"(advisor {settings.groq_model}, fast roles {settings.groq_fast_model})")

    engine = create_db_engine(settings.database_url.get_secret_value())
    connection = engine.connect()
    outer = connection.begin()
    db = Session(bind=connection, join_transaction_mode="create_savepoint", autoflush=False)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_environment] = lambda: FakeEnvironment(recorded_snapshot())
    try:
        client = TestClient(app)
        email = f"it-{uuid.uuid4().hex}@example.com"
        client.post("/auth/register", json={"name": "Demo User", "email": email, "password": PASSWORD, "consent": True})
        token = client.post("/auth/login", json={"email": email, "password": PASSWORD}).json()["access_token"]
        h = {"Authorization": f"Bearer {token}"}
        client.patch("/me", headers=h, json={"home_lat": 28.61, "home_lon": 77.21, "timezone": "Asia/Kolkata"})
        priya = client.post("/members", headers=h, json={"name": "Priya", "age": 34, "conditions": ["asthma"]}).json()
        client.post(f"/members/{priya['id']}/routines", headers=h,
                    json={"activity": "morning run", "start_time": "06:30", "days_of_week": DAILY})
        client.post("/members", headers=h, json={"name": "Papa", "age": 68, "conditions": ["heart_disease"]})
        response = client.get("/advice/today", headers=h)
        print(f"GET /advice/today -> {response.status_code}")
        print(_redact(json.dumps(response.json(), indent=2, ensure_ascii=False)))
    finally:
        db.close()
        outer.rollback()
        connection.close()
        engine.dispose()
        app.dependency_overrides.clear()
    for line in grab.lines:
        print(line)


if __name__ == "__main__":
    main()
