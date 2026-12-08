"""Synthetic family, settings and snapshots for the AI unit tests (no network, no DB)."""

import uuid
from datetime import time

from app.core.config import Settings
from app.models import FamilyMember, Routine
from app.services.risk import MemberProfile, assess
from tests.unit.risk.helpers import T0, make_snapshot

FAKE_DB_URL = "postgresql+psycopg://tester:fake-password@localhost:5432/ecohealth_test"
FAKE_GROQ_KEY = "gsk_FAKE_test_key_never_real_123"
FAKE_GEMINI_KEY = "AIza_FAKE_test_key_never_real_456"

USER_ID = uuid.UUID("11111111-2222-3333-4444-555555555555")
USER_EMAIL = "it-family-owner@example.com"
HOME_LAT, HOME_LON = "28.61", "77.21"


def make_settings(**overrides) -> Settings:
    """Settings that ignore backend/.env and the OS keys (explicit values win)."""
    values = {
        "database_url": FAKE_DB_URL,
        "groq_api_key": None,
        "gemini_api_key": None,
        "langfuse_public_key": None,
        "langfuse_secret_key": None,
        **overrides,
    }
    return Settings(_env_file=None, **values)


def member(name: str, age: int, conditions=(), relation: str | None = None, routines=()) -> FamilyMember:
    m = FamilyMember(id=uuid.uuid4(), user_id=USER_ID, name=name, age=age, conditions=list(conditions), sensitivity=1.0)
    m.routines = [
        Routine(id=uuid.uuid4(), activity=activity, start_time=start, days_of_week=list(days))
        for activity, start, days in routines
    ]
    if relation is not None:
        m.relation = relation  # not a column yet; the context builder reads it when present
    return m


def family() -> list[FamilyMember]:
    return [
        member("Priya Sharma", 34, ["asthma"], routines=[("Morning run with Rajesh", time(6, 30), ("mon", "wed", "fri"))]),
        member("Rajesh Sharma", 68, ["heart_disease", "rajesh_secret_code"],
               routines=[("Evening walk, call priya@example.com or +91 98765 43210", time(18, 0), ("sat",))]),
        member("Aarav", 6),
    ]


def smog_snapshot():
    return make_snapshot(pm25=180.0, pm10=260.0, temperature=14.0, rh=70, uv=2.0)


def heat_snapshot():
    return make_snapshot(pm25=20.0, pm10=40.0, temperature=43.0, rh=30, uv=10.0)


def clean_snapshot():
    return make_snapshot(pm25=5.0, pm10=10.0, temperature=24.0, rh=50, uv=1.0)


def assessments_for(members, snapshot) -> dict:
    return {m.id: assess(MemberProfile.model_validate(m), snapshot) for m in members}


NOW = T0
