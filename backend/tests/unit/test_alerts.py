"""Alerts: cursor, settings validation, dedupe keys, travel alert rule (no database)."""

import base64
import importlib.util
import json
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.constants import ALERT_LEVELS, ALERT_TITLE_MAX_LENGTH
from app.schemas.alert import AlertFeedback, AlertSettingsUpdate
from app.services.alerts import (
    InvalidCursorError,
    create_alert,
    decode_cursor,
    encode_cursor,
    hashed_key,
    settings_read,
)
from app.services.risk.risk_config import LEVEL_ORDER
from app.services.travel.alerts import plan_inputs_key, travel_alert
from app.services.travel.plan import build_plan
from tests.unit.travel.helpers import GOA, HEALTHY, NOW, PAPA, PRIYA, leh_trip, simple_trip

pytestmark = pytest.mark.unit


def test_alert_levels_match_the_risk_engine():
    assert ALERT_LEVELS == LEVEL_ORDER


# ---- cursor ----


def test_cursor_round_trip_is_opaque_and_exact():
    t = datetime(2026, 11, 29, 6, 30, 12, 345678, tzinfo=UTC)
    i = uuid.uuid4()
    cursor = encode_cursor(t, i)
    assert "=" not in cursor and str(i) not in cursor  # url-safe, not readable as-is
    assert decode_cursor(cursor) == (t, i)


def test_cursor_normalises_to_utc():
    ist = timezone(timedelta(hours=5, minutes=30))
    t = datetime(2026, 11, 29, 12, 0, tzinfo=ist)
    assert decode_cursor(encode_cursor(t, uuid.UUID(int=1)))[0] == t.astimezone(UTC)


def _b64(obj) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")


@pytest.mark.parametrize("cursor", [
    "", "not-base64!!", "x" * 201, _b64({"t": "2026-11-29T06:00:00+00:00"}),
    _b64({"t": "2026-11-29T06:00:00", "i": str(uuid.uuid4())}),  # naive time
    _b64({"t": "yesterday", "i": str(uuid.uuid4())}), _b64({"t": "2026-11-29T06:00:00+00:00", "i": "abc"}),
    _b64([1, 2]), base64.urlsafe_b64encode(b"\xff\xfe").decode(),
])
def test_invalid_cursors_are_rejected(cursor):
    with pytest.raises(InvalidCursorError):
        decode_cursor(cursor)


# ---- settings ----


def test_settings_defaults():
    s = settings_read(None)
    assert (s.daily_brief_email, s.browser_push, s.quiet_start, s.quiet_end) == (True, False, "22:00", "06:00")


def test_settings_partial_update_is_valid():
    body = AlertSettingsUpdate(quiet_start="23:30")
    assert body.model_dump(exclude_unset=True) == {"quiet_start": "23:30"}


@pytest.mark.parametrize("body", [
    {"quiet_start": "24:00"}, {"quiet_start": "7:00"}, {"quiet_end": "06:00:00"}, {"quiet_end": "noon"},
    {"daily_brief_email": "yes"}, {"browser_push": 1}, {"browser_push": None}, {"quiet_start": None},
    {"user_id": str(uuid.uuid4())},
])
def test_settings_validation_rejects(body):
    with pytest.raises(ValidationError):
        AlertSettingsUpdate.model_validate(body)


def test_feedback_must_be_a_real_boolean():
    assert AlertFeedback(useful=False).useful is False
    for value in ("true", 1, None):
        with pytest.raises(ValidationError):
            AlertFeedback.model_validate({"useful": value})


# ---- create_alert validation (before any database access) ----


@pytest.mark.parametrize("kwargs, message", [
    ({"alert_type": "fire"}, "type"),
    ({"level": "Extreme"}, "level"),
    ({"title": "  "}, "title"),
    ({"title": "x" * (ALERT_TITLE_MAX_LENGTH + 1)}, "title"),
    ({"body": ""}, "body"),
    ({"dedupe_key": "k" * 201}, "dedupe_key"),
    ({"member_ids": [uuid.uuid4() for _ in range(11)]}, "member_ids"),
])
def test_create_alert_validates_input(kwargs, message):
    args = {"alert_type": "air", "level": "High", "title": "Title", "body": "Body", **kwargs}
    with pytest.raises(ValueError, match=message):
        create_alert(None, uuid.uuid4(), **args)  # type: ignore[arg-type]


# ---- dedupe keys ----


def test_hashed_key_is_stable_and_order_independent_for_dicts():
    assert hashed_key("p", {"a": 1, "b": [1, 2]}) == hashed_key("p", {"b": [1, 2], "a": 1})
    assert hashed_key("p", {"a": 1}) != hashed_key("p", {"a": 2})
    assert len(hashed_key("travel:" + str(uuid.uuid4()), {})) <= 200


def test_plan_inputs_key_changes_only_with_plan_inputs():
    trip = leh_trip()
    key = plan_inputs_key(trip)
    assert key.startswith(f"travel:{trip.trip_id}:")
    assert plan_inputs_key(replace(trip, name="Renamed", trip_type="trek")) == key  # not a plan input for levels
    moved = replace(trip, stops=[replace(trip.stops[0], lat=28.7), *trip.stops[1:]])
    assert plan_inputs_key(moved) != key
    assert plan_inputs_key(replace(trip, travellers=[PAPA])) != key
    older = replace(PAPA, profile=PAPA.profile.model_copy(update={"age": 75}))
    assert plan_inputs_key(replace(trip, travellers=[older, PRIYA])) != key


# ---- travel alert rule ----


def test_travel_alert_for_high_risk_trip():
    trip = leh_trip()
    spec = travel_alert(build_plan(trip, {}, NOW), trip)  # altitude only: Papa High or above
    assert spec is not None
    assert LEVEL_ORDER.index(spec.level) >= LEVEL_ORDER.index("High")
    assert spec.title.startswith(f"Leh trip: {spec.level} risk for Papa")
    assert PAPA.member_id in spec.member_ids
    assert "Trip Health Plan" in spec.body and spec.dedupe_key == plan_inputs_key(trip)


def test_no_travel_alert_for_low_risk_trip():
    trip = simple_trip(GOA, travellers=(HEALTHY,))
    assert travel_alert(build_plan(trip, {}, NOW), trip) is None


def test_travel_alert_title_is_truncated():
    trip = replace(leh_trip(), name="L" * 100)
    spec = travel_alert(build_plan(trip, {}, NOW), trip)
    assert len(spec.title) <= ALERT_TITLE_MAX_LENGTH and spec.title.endswith("…")


# ---- dev seed script ----


def test_seed_script_refuses_production(monkeypatch, capsys):
    path = Path(__file__).resolve().parents[3] / "scripts" / "seed_alerts.py"
    spec = importlib.util.spec_from_file_location("seed_alerts", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    class ProdSettings:
        app_env = "production"

    monkeypatch.setattr(module, "get_settings", lambda: ProdSettings())
    monkeypatch.setattr("sys.argv", ["seed_alerts.py", "--email", "someone@example.com"])
    assert module.main() == 1
    assert "Refusing" in capsys.readouterr().out
