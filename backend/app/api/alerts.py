"""/alerts: the current user's alert feed and feedback (docs/alerts.md).

Another user's alert returns 404, exactly like a missing one.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentUser, DbDep
from app.core.constants import AlertType
from app.schemas.alert import AlertFeedback, AlertPage, AlertRead
from app.services import alerts
from app.services.alerts import InvalidCursorError
from app.services.family import NotFoundError

router = APIRouter(prefix="/alerts", tags=["alerts"])


@router.get("", response_model=AlertPage)
def list_alerts(
    user: CurrentUser,
    db: DbDep,
    alert_type: Annotated[AlertType | None, Query(alias="type")] = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> AlertPage:
    """Newest first, 20 per page. Pass next_cursor back as `cursor` for the next page."""
    try:
        items, next_cursor = alerts.list_alerts(db, user, alert_type, cursor)
    except InvalidCursorError:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Invalid cursor") from None
    return AlertPage(items=[AlertRead.model_validate(a) for a in items], next_cursor=next_cursor)


@router.post("/{alert_id}/feedback", response_model=AlertRead)
def alert_feedback(alert_id: uuid.UUID, body: AlertFeedback, user: CurrentUser, db: DbDep) -> AlertRead:
    """Was this alert useful? Can be changed later (the latest answer counts)."""
    try:
        alert = alerts.get_alert(db, user, alert_id)
    except NotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found") from None
    alerts.set_feedback(alert, body.useful)
    db.commit()
    db.refresh(alert)
    return AlertRead.model_validate(alert)
