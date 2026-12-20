"""/me: current user's profile, deletion, data export and alert settings."""

import asyncio
import logging
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.auth import clear_refresh_cookie
from app.api.deps import CurrentUser, DbDep, SettingsDep
from app.api.trips import TravelEnvDep
from app.models import Alert, FamilyMember
from app.schemas.alert import AlertExport, AlertSettingsRead, AlertSettingsUpdate
from app.schemas.auth import MemberExport, UserExport
from app.schemas.user import UserRead, UserUpdate
from app.schemas.advice import AdviceExport
from app.schemas.health import EmergencyCard, EmergencyHospital
from app.services.travel.hospitals import nearest
from app.services import advice, alerts, chat, family, memory, trips
from app.services.alerts import AlertSettingsError

router = APIRouter(prefix="/me", tags=["me"])
logger = logging.getLogger(__name__)

HOSPITAL_TIMEOUT_SECONDS = 40.0  # Overpass can take 20-40 s on a cold cache (then cached 30 days)
EMERGENCY_NOTE = (
    "In an emergency in India call 112 (all emergencies) or 108 (ambulance in most states). "
    "Hospitals are the nearest ones recorded in OpenStreetMap near your home area; distances are "
    "straight-line estimates and details may be out of date, so confirm before you travel. "
    "Hospital data © OpenStreetMap contributors (ODbL)."
)
NO_HOME_NOTE = "Set your home location to see the nearest hospitals."
HOSPITALS_UNAVAILABLE_NOTE = "Hospital information is temporarily unavailable. Please try again later."
NO_HOSPITALS_NEAR_HOME_NOTE = "No hospital is recorded in OpenStreetMap within 60 km of your home area."


@router.get("", response_model=UserRead)
def read_me(user: CurrentUser, db: DbDep) -> UserRead:
    if family.ensure_self_member(db, user):  # the self member always exists
        db.commit()
        db.refresh(user)
    return UserRead.model_validate(user)


@router.patch("", response_model=UserRead)
def update_me(body: UserUpdate, user: CurrentUser, db: DbDep) -> UserRead:
    # exclude_unset: omitted fields stay unchanged (a plain model_dump would null them).
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(user, field, value)
    db.commit()
    db.refresh(user)
    return UserRead.model_validate(user)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def delete_me(user: CurrentUser, db: DbDep, response: Response, settings: SettingsDep) -> Response:
    """Delete the account and ALL its data (members, routines, refresh tokens, trips,
    alerts, alert settings, advice, AI usage counts, chat and memory cascade in PostgreSQL)."""
    db.delete(user)
    db.commit()
    response.status_code = status.HTTP_204_NO_CONTENT
    clear_refresh_cookie(response, settings)
    return response


@router.get("/export", response_model=UserExport)
def export_me(user: CurrentUser, db: DbDep) -> UserExport:
    members = db.execute(
        select(FamilyMember)
        .where(FamilyMember.user_id == user.id)
        .options(selectinload(FamilyMember.routines))
        .order_by(FamilyMember.created_at)
    ).scalars()
    user_alerts = db.execute(
        select(Alert).where(Alert.user_id == user.id).order_by(Alert.created_at.desc(), Alert.id)
    ).scalars()
    return UserExport(
        exported_at=datetime.now(UTC),
        user=UserRead.model_validate(user),
        members=[MemberExport.model_validate(m) for m in members],  # nested routines via from_attributes
        trips=[trips.to_read(t) for t in trips.list_trips(db, user)],
        alerts=[AlertExport.model_validate(a) for a in user_alerts],
        alert_settings=alerts.settings_read(alerts.get_settings_row(db, user)),
        advice=[AdviceExport.model_validate(a) for a in advice.list_for_export(db, user)],
        chat_conversations=chat.list_for_export(db, user),
        memory=memory.list_views(db, user),
    )


@router.get("/alert-settings", response_model=AlertSettingsRead)
def read_alert_settings(user: CurrentUser, db: DbDep) -> AlertSettingsRead:
    """The user's alert settings; the defaults if never changed."""
    return alerts.settings_read(alerts.get_settings_row(db, user))


@router.patch("/alert-settings", response_model=AlertSettingsRead)
def update_alert_settings(body: AlertSettingsUpdate, user: CurrentUser, db: DbDep) -> AlertSettingsRead:
    """Partial update (omitted fields stay unchanged); returns the full settings."""
    try:
        row = alerts.update_settings(db, user, body)
    except AlertSettingsError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from None
    db.commit()
    return alerts.settings_read(row)


@router.get("/emergency", response_model=EmergencyCard)
async def emergency_card(user: CurrentUser, environment: TravelEnvDep) -> EmergencyCard:
    """Home emergency card: the 3 nearest hospitals to home (cached OpenStreetMap lookup,
    shared with Travel Mode) and the user's emergency contacts. Never fails on provider errors."""
    contacts = list(user.emergency_contacts or [])
    note = EMERGENCY_NOTE
    hospitals: list[EmergencyHospital] = []
    hospitals_status = "found"
    if user.home_lat is None or user.home_lon is None:
        note = f"{NO_HOME_NOTE} {EMERGENCY_NOTE}"
        hospitals_status = "no_home"
    elif environment is None:
        note = f"{HOSPITALS_UNAVAILABLE_NOTE} {EMERGENCY_NOTE}"
        hospitals_status = "unavailable"
    else:
        lat, lon = float(user.home_lat), float(user.home_lon)
        try:
            cached = await asyncio.wait_for(environment.get_hospitals(lat, lon), timeout=HOSPITAL_TIMEOUT_SECONDS)
            report = cached.value if cached is not None else None
        except Exception as exc:  # noqa: BLE001 - the card still shows the contacts
            logger.warning("Emergency card: hospital lookup failed (%s)", type(exc).__name__)
            report = None
        if report is None:
            note = f"{HOSPITALS_UNAVAILABLE_NOTE} {EMERGENCY_NOTE}"
            hospitals_status = "unavailable"
        else:
            hospitals = [EmergencyHospital(**h.__dict__) for h in nearest(report, lat, lon)]
            if not hospitals:
                note = f"{NO_HOSPITALS_NEAR_HOME_NOTE} {EMERGENCY_NOTE}"
                hospitals_status = "none_found"
    return EmergencyCard(hospitals=hospitals, hospitals_status=hospitals_status, contacts=contacts, note=note)
