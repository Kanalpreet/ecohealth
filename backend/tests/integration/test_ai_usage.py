"""ai_usage_daily + SqlUsageStore on real Supabase (rolled back after each test).

Uses a far-future day so the global sum is not affected by real usage rows.
"""

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.ai.usage import SqlUsageStore, UsageLimiter
from app.core.config import get_settings
from app.models import AiUsageDaily, User
from tests.integration.conftest import unique_email

pytestmark = pytest.mark.integration

TEST_DAY = date(2099, 1, 1)


def add_user(session) -> User:
    user = User(name="Usage Test", email=unique_email(), password_hash="fake-hash-not-real")
    session.add(user)
    session.flush()
    return user


def test_increment_decrement_and_global_sum(db_session):
    store = SqlUsageStore(db_session)
    alice, bob = add_user(db_session), add_user(db_session)
    assert store.counts(alice.id, TEST_DAY) == (0, 0)
    assert store.increment(alice.id, TEST_DAY) == (1, 1)
    assert store.increment(alice.id, TEST_DAY) == (2, 2)
    assert store.increment(bob.id, TEST_DAY) == (1, 3)
    store.decrement(alice.id, TEST_DAY)
    assert store.counts(alice.id, TEST_DAY) == (1, 2)
    store.decrement(bob.id, TEST_DAY)
    store.decrement(bob.id, TEST_DAY)  # never below zero
    assert store.counts(bob.id, TEST_DAY) == (0, 1)


def test_limiter_with_the_database_store(db_session):
    settings = get_settings().model_copy(update={"ai_enabled": True, "ai_user_daily_run_limit": 1, "ai_global_daily_run_limit": 100})
    user = add_user(db_session)
    limiter = UsageLimiter(SqlUsageStore(db_session), settings, clock=lambda: datetime(2099, 1, 1, 12, tzinfo=UTC))
    assert limiter.try_acquire(user.id).allowed
    refused = limiter.try_acquire(user.id)
    assert not refused.allowed and refused.reason == "user_limit"
    row = db_session.scalar(select(AiUsageDaily).where(AiUsageDaily.user_id == user.id))
    assert row.runs == 1 and row.day == TEST_DAY


def test_runs_cannot_be_negative_and_rows_cascade_with_the_user(db_session):
    user = add_user(db_session)
    SqlUsageStore(db_session).increment(user.id, TEST_DAY)
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.execute(text("UPDATE ai_usage_daily SET runs = -1 WHERE user_id = :u"), {"u": user.id})
    db_session.execute(text("DELETE FROM users WHERE id = :u"), {"u": user.id})
    assert db_session.scalar(text("SELECT count(*) FROM ai_usage_daily WHERE user_id = :u"), {"u": user.id}) == 0


def test_rls_is_enabled(db_session):
    assert db_session.scalar(text("SELECT relrowsecurity FROM pg_class WHERE relname = 'ai_usage_daily'")) is True
