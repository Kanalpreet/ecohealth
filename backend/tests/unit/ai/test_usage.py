"""Usage limits (in-memory store): per-user and global daily caps, refusal never consumes."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.ai.usage import InMemoryUsageStore, UsageLimiter
from tests.unit.ai.helpers import make_settings

pytestmark = pytest.mark.unit

ALICE, BOB, CAROL = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 29, 23, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def limiter(user_limit=2, global_limit=100, **settings):
    clock = Clock()
    store = InMemoryUsageStore()
    s = make_settings(ai_user_daily_run_limit=user_limit, ai_global_daily_run_limit=global_limit, **settings)
    return UsageLimiter(store, s, clock), store, clock


def test_user_limit_allows_then_refuses_without_consuming():
    lim, store, _ = limiter(user_limit=2)
    assert [lim.try_acquire(ALICE).allowed for _ in range(2)] == [True, True]
    refused = lim.try_acquire(ALICE)
    assert not refused.allowed and refused.reason == "user_limit"
    assert refused.user_runs == 2 and refused.user_limit == 2
    assert store.counts(ALICE, lim._day()) == (2, 2)  # the refusal was given back
    assert lim.try_acquire(BOB).allowed  # other users are unaffected


def test_global_limit_applies_across_users():
    lim, store, _ = limiter(user_limit=5, global_limit=3)
    assert lim.try_acquire(ALICE).allowed and lim.try_acquire(BOB).allowed and lim.try_acquire(CAROL).allowed
    refused = lim.try_acquire(ALICE)
    assert not refused.allowed and refused.reason == "global_limit" and refused.global_runs == 3
    assert store.counts(ALICE, lim._day()) == (1, 3)


def test_limits_reset_on_the_next_utc_day():
    lim, _, clock = limiter(user_limit=1)
    assert lim.try_acquire(ALICE).allowed and not lim.try_acquire(ALICE).allowed
    clock.now += timedelta(hours=1)  # 00:00 UTC next day (05:30 IST)
    assert lim.try_acquire(ALICE).allowed


def test_ai_disabled_refuses_without_counting():
    lim, store, _ = limiter(ai_enabled=False)
    decision = lim.try_acquire(ALICE)
    assert not decision.allowed and decision.reason == "ai_disabled"
    assert store.runs == {}


def test_zero_limit_means_template_only():
    lim, _, _ = limiter(user_limit=0)
    assert lim.try_acquire(ALICE).reason == "user_limit"


def test_remaining_is_the_smaller_of_both_limits():
    lim, _, _ = limiter(user_limit=3, global_limit=10)
    lim.try_acquire(ALICE)
    assert lim.remaining(ALICE) == 2
    lim2, _, _ = limiter(user_limit=3, global_limit=1)
    lim2.try_acquire(BOB)
    assert lim2.remaining(ALICE) == 0
