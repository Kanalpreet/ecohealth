"""/me: current user's profile, deletion, data export and alert settings."""

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.auth import clear_refresh_cookie
from app.api.deps import CurrentUser, DbDep, SettingsDep
from app.models import Alert, FamilyMember
from app.schemas.alert import AlertExport, AlertSettingsRead, AlertSettingsUpdate
from app.schemas.auth import MemberExport, UserExport
from app.schemas.user import UserRead, UserUpdate
from app.schemas.advice import AdviceExport
from app.services import advice, alerts, trips
from app.services.alerts import AlertSettingsError

router = APIRouter(prefix="/me", tags=["me"])


@router.get("", response_model=UserRead)
def read_me(user: CurrentUser) -> UserRead:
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
    alerts, alert settings, advice and AI usage counts cascade in PostgreSQL)."""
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
