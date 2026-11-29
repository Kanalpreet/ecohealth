"""Alerts, alert settings, travel alerts, export and account deletion (Supabase, rolled back)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.models import Alert, Trip, User, UserAlertSettings
from app.services import alerts
from tests.integration.conftest import new_user
from tests.integration.test_api_trip_plan import PAPA, FakeTravelEnvironment, leh_trip_body

pytestmark = pytest.mark.integration


def user_id(client, headers) -> uuid.UUID:
    return uuid.UUID(client.get("/me", headers=headers).json()["id"])


def add_alerts(db, uid, n, alert_type="air", start=0):
    for i in range(start, start + n):
        alerts.create_alert(db, uid, alert_type=alert_type, level="High", title=f"Alert {i}", body="Body")
    db.commit()


@pytest.fixture
def travel_env(client):
    from app.api.trips import get_travel_environment
    from main import app

    fake = FakeTravelEnvironment()
    app.dependency_overrides[get_travel_environment] = lambda: fake
    return fake


def travel_alerts(db, uid):
    db.expire_all()
    return list(db.execute(select(Alert).where(Alert.user_id == uid, Alert.type == "travel")).scalars())


# ---- feed ----


def test_list_newest_first_with_pagination(client, db_session):
    _, h = new_user(client)
    uid = user_id(client, h)
    add_alerts(db_session, uid, 25)
    first = client.get("/alerts", headers=h)
    assert first.status_code == 200
    page1 = first.json()
    assert len(page1["items"]) == 20 and page1["next_cursor"]
    item = page1["items"][0]
    assert set(item) >= {"id", "created_at", "type", "level", "title", "body", "member_ids"}
    page2 = client.get("/alerts", headers=h, params={"cursor": page1["next_cursor"]}).json()
    assert len(page2["items"]) == 5 and page2["next_cursor"] is None
    ids = [a["id"] for a in page1["items"] + page2["items"]]
    assert len(set(ids)) == 25  # no duplicates or gaps across pages
    times = [a["created_at"] for a in page1["items"] + page2["items"]]
    assert times == sorted(times, reverse=True)


def test_newer_alerts_come_first(client, db_session):
    _, h = new_user(client)
    uid = user_id(client, h)
    add_alerts(db_session, uid, 2)
    old = db_session.execute(select(Alert).where(Alert.user_id == uid, Alert.title == "Alert 0")).scalar_one()
    db_session.execute(update(Alert).where(Alert.id == old.id).values(created_at=datetime.now(UTC) - timedelta(days=2)))
    db_session.commit()
    items = client.get("/alerts", headers=h).json()["items"]
    assert [a["title"] for a in items] == ["Alert 1", "Alert 0"]


def test_type_filter(client, db_session):
    _, h = new_user(client)
    uid = user_id(client, h)
    add_alerts(db_session, uid, 3, "air")
    add_alerts(db_session, uid, 2, "weather", start=3)
    weather = client.get("/alerts", headers=h, params={"type": "weather"}).json()
    assert [a["type"] for a in weather["items"]] == ["weather", "weather"] and weather["next_cursor"] is None
    assert client.get("/alerts", headers=h, params={"type": "fire"}).status_code == 422


def test_invalid_cursor_is_422(client):
    _, h = new_user(client)
    r = client.get("/alerts", headers=h, params={"cursor": "garbage!"})
    assert r.status_code == 422 and r.json()["detail"] == "Invalid cursor"


def test_empty_feed(client):
    _, h = new_user(client)
    assert client.get("/alerts", headers=h).json() == {"items": [], "next_cursor": None}


def test_alerts_require_authentication(client):
    assert client.get("/alerts").status_code == 401
    assert client.post(f"/alerts/{uuid.uuid4()}/feedback", json={"useful": True}).status_code == 401
    assert client.get("/me/alert-settings").status_code == 401


# ---- feedback ----


def test_feedback_set_and_change(client, db_session):
    _, h = new_user(client)
    uid = user_id(client, h)
    add_alerts(db_session, uid, 1)
    alert_id = client.get("/alerts", headers=h).json()["items"][0]["id"]
    r = client.post(f"/alerts/{alert_id}/feedback", headers=h, json={"useful": True})
    assert r.status_code == 200 and r.json()["useful"] is True
    first_at = db_session.get(Alert, uuid.UUID(alert_id)).feedback_at
    assert first_at is not None
    r = client.post(f"/alerts/{alert_id}/feedback", headers=h, json={"useful": False})
    assert r.status_code == 200 and r.json()["useful"] is False
    db_session.expire_all()
    assert db_session.get(Alert, uuid.UUID(alert_id)).feedback_at >= first_at
    assert client.post(f"/alerts/{alert_id}/feedback", headers=h, json={"useful": "yes"}).status_code == 422


def test_other_users_alerts_are_invisible_and_404(client, db_session):
    _, a = new_user(client)
    add_alerts(db_session, user_id(client, a), 1)
    alert_id = client.get("/alerts", headers=a).json()["items"][0]["id"]
    _, b = new_user(client)
    assert client.get("/alerts", headers=b).json()["items"] == []
    assert client.post(f"/alerts/{alert_id}/feedback", headers=b, json={"useful": True}).status_code == 404
    assert client.post(f"/alerts/{uuid.uuid4()}/feedback", headers=b, json={"useful": True}).status_code == 404
    db_session.expire_all()
    assert db_session.get(Alert, uuid.UUID(alert_id)).useful is None


# ---- settings ----


def test_settings_defaults_without_a_row(client, db_session):
    _, h = new_user(client)
    r = client.get("/me/alert-settings", headers=h)
    assert r.status_code == 200
    assert r.json() == {"daily_brief_email": True, "browser_push": False, "quiet_start": "22:00", "quiet_end": "06:00"}
    assert db_session.get(UserAlertSettings, user_id(client, h)) is None


def test_settings_partial_updates(client, db_session):
    _, h = new_user(client)
    r = client.patch("/me/alert-settings", headers=h, json={"browser_push": True})
    assert r.status_code == 200
    assert r.json() == {"daily_brief_email": True, "browser_push": True, "quiet_start": "22:00", "quiet_end": "06:00"}
    r = client.patch("/me/alert-settings", headers=h, json={"quiet_start": "23:15", "daily_brief_email": False})
    assert r.json() == {"daily_brief_email": False, "browser_push": True, "quiet_start": "23:15", "quiet_end": "06:00"}
    assert client.get("/me/alert-settings", headers=h).json()["quiet_start"] == "23:15"
    row = db_session.get(UserAlertSettings, user_id(client, h))
    assert row is not None and row.updated_at is not None


@pytest.mark.parametrize("body", [{"quiet_start": "25:00"}, {"quiet_end": None}, {"browser_push": "on"},
                                  {"quiet_start": "06:00"}, {"user_id": str(uuid.uuid4())}])
def test_settings_invalid_updates_are_422(client, body):
    _, h = new_user(client)
    assert client.patch("/me/alert-settings", headers=h, json=body).status_code == 422


# ---- create_alert ----


def test_create_alert_dedupe(client, db_session):
    _, h = new_user(client)
    uid = user_id(client, h)
    kwargs = dict(alert_type="air", level="High", title="Poor air", body="Body", dedupe_key="air:2026-11-29")
    assert alerts.create_alert(db_session, uid, **kwargs) is not None
    assert alerts.create_alert(db_session, uid, **kwargs) is None  # same key: not created twice
    assert alerts.create_alert(db_session, uid, **{**kwargs, "dedupe_key": None}) is not None
    assert alerts.create_alert(db_session, uid, **{**kwargs, "dedupe_key": None}) is not None  # NULL never conflicts
    _, other = new_user(client)
    assert alerts.create_alert(db_session, user_id(client, other), **kwargs) is not None  # per user
    db_session.commit()
    count = db_session.execute(select(func.count()).select_from(Alert).where(Alert.user_id == uid)).scalar_one()
    assert count == 3


def test_create_alert_rejects_other_users_members_and_trips(client, db_session, travel_env):
    _, a = new_user(client)
    papa = client.post("/members", headers=a, json=PAPA).json()["id"]
    trip = client.post("/trips", headers=a, json=leh_trip_body([papa])).json()["id"]
    _, b = new_user(client)
    uid_b = user_id(client, b)
    with pytest.raises(ValueError, match="member_ids"):
        alerts.create_alert(db_session, uid_b, alert_type="family", level="High", title="t", body="b",
                            member_ids=[uuid.UUID(papa)])
    with pytest.raises(ValueError, match="trip_id"):
        alerts.create_alert(db_session, uid_b, alert_type="travel", level="High", title="t", body="b",
                            trip_id=uuid.UUID(trip))


def test_database_constraints(client, db_session):
    _, h = new_user(client)
    uid = user_id(client, h)
    db_session.add(Alert(user_id=uid, type="fire", level="High", title="t", body="b"))
    with pytest.raises(IntegrityError, match="ck_alerts_type_valid"):
        db_session.flush()
    db_session.rollback()
    db_session.add(Alert(user_id=uid, type="air", level="High", title="t", body="b", useful=True))
    with pytest.raises(IntegrityError, match="ck_alerts_feedback_together"):
        db_session.flush()
    db_session.rollback()


def test_cleanup_removes_alerts_older_than_90_days(client, db_session):
    _, h = new_user(client)
    uid = user_id(client, h)
    add_alerts(db_session, uid, 2)
    old = db_session.execute(select(Alert).where(Alert.user_id == uid, Alert.title == "Alert 0")).scalar_one()
    db_session.execute(update(Alert).where(Alert.id == old.id).values(created_at=datetime.now(UTC) - timedelta(days=91)))
    assert alerts.cleanup_old_alerts(db_session) >= 1
    db_session.commit()
    titles = [a["title"] for a in client.get("/alerts", headers=h).json()["items"]]
    assert titles == ["Alert 1"]


# ---- travel alerts ----


def test_travel_alert_created_once_for_a_high_risk_trip(client, db_session, travel_env):
    _, h = new_user(client)
    uid = user_id(client, h)
    papa = client.post("/members", headers=h, json=PAPA).json()["id"]
    body = leh_trip_body([papa])
    r = client.post("/trips", headers=h, json=body)
    assert r.status_code == 201
    trip_id = r.json()["id"]
    (alert,) = travel_alerts(db_session, uid)
    assert alert.trip_id == uuid.UUID(trip_id) and alert.member_ids == [uuid.UUID(papa)]
    assert alert.title.startswith("Leh trip: ") and "risk for Papa" in alert.title
    assert alert.level in ("High", "Very High", "Dangerous")

    client.patch(f"/trips/{trip_id}", headers=h, json={"name": "Renamed trip"})  # not a plan input
    client.patch(f"/trips/{trip_id}", headers=h, json={"stops": body["stops"]})  # same inputs: deduplicated
    assert len(travel_alerts(db_session, uid)) == 1
    feed = client.get("/alerts", headers=h, params={"type": "travel"}).json()["items"]
    assert len(feed) == 1 and feed[0]["trip_id"] == trip_id

    shorter = body["stops"][:2]
    shorter[1] = {**shorter[1], "leave_date": body["end_date"]}
    assert client.patch(f"/trips/{trip_id}", headers=h, json={"stops": shorter}).status_code == 200
    assert len(travel_alerts(db_session, uid)) == 2  # the plan inputs changed


def test_no_travel_alert_for_a_low_risk_trip(client, db_session, travel_env):
    _, h = new_user(client)
    uid = user_id(client, h)
    ravi = client.post("/members", headers=h, json={"name": "Ravi", "age": 30}).json()["id"]
    start = datetime.now(UTC).date() + timedelta(days=40)
    body = {
        "name": "Shimla weekend", "trip_type": "holiday", "start_date": start.isoformat(),
        "end_date": (start + timedelta(days=2)).isoformat(), "member_ids": [ravi],
        "stops": [{"place": "Delhi", "lat": 28.61, "lon": 77.21, "arrive_date": start.isoformat(),
                   "leave_date": (start + timedelta(days=2)).isoformat()}],
    }
    # Delhi normals in the fake: 27-38 °C, no High level for a healthy adult at 216 m.
    assert client.post("/trips", headers=h, json=body).status_code == 201
    assert travel_alerts(db_session, uid) == []
    assert "normals" in travel_env.calls  # the plan did run


def test_travel_alert_failure_never_fails_the_trip(client, db_session, travel_env, monkeypatch):
    from app.api import trips as trips_api

    def boom(*args, **kwargs):
        raise RuntimeError("alert step broken")

    monkeypatch.setattr(trips_api, "travel_alert", boom)
    _, h = new_user(client)
    papa = client.post("/members", headers=h, json=PAPA).json()["id"]
    r = client.post("/trips", headers=h, json=leh_trip_body([papa]))
    assert r.status_code == 201 and r.json()["name"] == "Leh trip"
    assert travel_alerts(db_session, user_id(client, h)) == []


def test_deleting_a_trip_keeps_its_alerts(client, db_session, travel_env):
    _, h = new_user(client)
    uid = user_id(client, h)
    papa = client.post("/members", headers=h, json=PAPA).json()["id"]
    trip_id = client.post("/trips", headers=h, json=leh_trip_body([papa])).json()["id"]
    assert client.delete(f"/trips/{trip_id}", headers=h).status_code == 204
    (alert,) = travel_alerts(db_session, uid)
    assert alert.trip_id is None  # ON DELETE SET NULL


# ---- export and deletion ----


def test_export_includes_trips_alerts_and_settings(client, db_session, travel_env):
    _, h = new_user(client)
    papa = client.post("/members", headers=h, json=PAPA).json()["id"]
    client.post("/trips", headers=h, json=leh_trip_body([papa]))
    client.patch("/me/alert-settings", headers=h, json={"browser_push": True})
    alert_id = client.get("/alerts", headers=h).json()["items"][0]["id"]
    client.post(f"/alerts/{alert_id}/feedback", headers=h, json={"useful": True})
    data = client.get("/me/export", headers=h).json()
    assert data["trips"][0]["name"] == "Leh trip" and len(data["trips"][0]["stops"]) == 3
    assert data["alerts"][0]["type"] == "travel" and data["alerts"][0]["useful"] is True
    assert data["alerts"][0]["feedback_at"]
    assert data["alert_settings"]["browser_push"] is True
    assert "dedupe_key" not in data["alerts"][0]


def test_export_with_default_settings(client):
    _, h = new_user(client)
    data = client.get("/me/export", headers=h).json()
    assert data["trips"] == [] and data["alerts"] == []
    assert data["alert_settings"]["quiet_start"] == "22:00"


def test_delete_me_cascades_trips_alerts_and_settings(client, db_session, travel_env):
    _, h = new_user(client)
    uid = user_id(client, h)
    papa = client.post("/members", headers=h, json=PAPA).json()["id"]
    client.post("/trips", headers=h, json=leh_trip_body([papa]))
    client.patch("/me/alert-settings", headers=h, json={"browser_push": True})
    add_alerts(db_session, uid, 2)
    assert client.delete("/me", headers=h).status_code == 204
    db_session.expire_all()
    assert db_session.get(User, uid) is None
    for model in (Alert, Trip):
        assert db_session.execute(select(func.count()).select_from(model).where(model.user_id == uid)).scalar_one() == 0
    assert db_session.get(UserAlertSettings, uid) is None
