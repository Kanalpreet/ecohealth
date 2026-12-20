"""Alerts and alert settings, ALWAYS scoped to their owner (docs/alerts.md).

create_alert() is the ONE way alerts are created (the trip flow now, the scheduler in
backend go 12 later). Functions never commit; the caller owns the transaction.
"""

import base64
import binascii
import hashlib
import json
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import and_, delete, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.constants import (
    ALERT_ACTION_URL_MAX_LENGTH,
    ALERT_BODY_MAX_LENGTH,
    ALERT_DEDUPE_KEY_MAX_LENGTH,
    ALERT_LEVELS,
    ALERT_MAX_MEMBER_IDS,
    ALERT_RETENTION_DAYS,
    ALERT_TITLE_MAX_LENGTH,
    ALERT_TYPES,
    ALERTS_PAGE_SIZE,
)
from app.models import Alert, FamilyMember, Trip, User, UserAlertSettings
from app.models.alert import DEFAULT_QUIET_END, DEFAULT_QUIET_START
from app.schemas.alert import AlertSettingsRead, AlertSettingsUpdate
from app.services.family import NotFoundError

UNIQUE_DEDUPE = "uq_alerts_user_id_dedupe_key"


class InvalidCursorError(ValueError):
    """The cursor is not one we issued (422, no details echoed)."""


class AlertSettingsError(ValueError):
    """Business-rule violation in alert settings (422)."""


# ---------------------------------------------------------------------------
# Cursor: opaque base64url of {"t": created_at ISO, "i": id}
# ---------------------------------------------------------------------------


def encode_cursor(created_at: datetime, alert_id: uuid.UUID) -> str:
    raw = json.dumps({"t": created_at.astimezone(UTC).isoformat(), "i": str(alert_id)}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    if not cursor or len(cursor) > 200:
        raise InvalidCursorError("invalid cursor")
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        data = json.loads(raw)
        created_at = datetime.fromisoformat(data["t"])
        alert_id = uuid.UUID(data["i"])
    except (binascii.Error, ValueError, KeyError, TypeError, UnicodeDecodeError):
        raise InvalidCursorError("invalid cursor") from None
    if created_at.tzinfo is None:
        raise InvalidCursorError("invalid cursor")
    return created_at, alert_id


# ---------------------------------------------------------------------------
# Reading and feedback
# ---------------------------------------------------------------------------


def list_alerts(
    db: Session, user: User, alert_type: str | None = None, cursor: str | None = None, limit: int = ALERTS_PAGE_SIZE
) -> tuple[list[Alert], str | None]:
    """Newest first (created_at DESC, id ASC as tie-break); next_cursor None at the end."""
    stmt = select(Alert).where(Alert.user_id == user.id)
    if alert_type is not None:
        stmt = stmt.where(Alert.type == alert_type)
    if cursor:
        after_time, after_id = decode_cursor(cursor)
        stmt = stmt.where(or_(Alert.created_at < after_time, and_(Alert.created_at == after_time, Alert.id > after_id)))
    rows = list(db.execute(stmt.order_by(Alert.created_at.desc(), Alert.id).limit(limit + 1)).scalars())
    if len(rows) > limit:
        last = rows[limit - 1]
        return rows[:limit], encode_cursor(last.created_at, last.id)
    return rows, None


def get_alert(db: Session, user: User, alert_id: uuid.UUID) -> Alert:
    alert = db.execute(select(Alert).where(Alert.id == alert_id, Alert.user_id == user.id)).scalar_one_or_none()
    if alert is None:
        raise NotFoundError
    return alert


def set_feedback(alert: Alert, useful: bool, now: datetime | None = None) -> Alert:
    """Set (or change) the feedback; feedback_at is the time of the latest answer."""
    alert.useful = useful
    alert.feedback_at = now or datetime.now(UTC)
    return alert


# ---------------------------------------------------------------------------
# Settings (missing row = defaults)
# ---------------------------------------------------------------------------


def _hhmm(value: time) -> str:
    return value.strftime("%H:%M")


def _parse(value: str) -> time:
    return time.fromisoformat(value)


def settings_read(row: UserAlertSettings | None) -> AlertSettingsRead:
    if row is None:
        return AlertSettingsRead(
            daily_brief_email=True, browser_push=False,
            quiet_start=_hhmm(DEFAULT_QUIET_START), quiet_end=_hhmm(DEFAULT_QUIET_END),
        )
    return AlertSettingsRead(
        daily_brief_email=row.daily_brief_email, browser_push=row.browser_push,
        quiet_start=_hhmm(row.quiet_start), quiet_end=_hhmm(row.quiet_end),
    )


def get_settings_row(db: Session, user: User) -> UserAlertSettings | None:
    return db.get(UserAlertSettings, user.id)


def update_settings(db: Session, user: User, changes: AlertSettingsUpdate) -> UserAlertSettings:
    """Partial update; creates the row (from the defaults) on first change.
    quiet_start and quiet_end must differ (equal times would make the quiet period ambiguous)."""
    row = get_settings_row(db, user)
    current = settings_read(row)
    merged = current.model_copy(update=changes.model_dump(exclude_unset=True))
    if merged.quiet_start == merged.quiet_end:
        raise AlertSettingsError("quiet_start and quiet_end must be different times")
    if row is None:
        row = UserAlertSettings(user_id=user.id)
        db.add(row)
    row.daily_brief_email = merged.daily_brief_email
    row.browser_push = merged.browser_push
    row.quiet_start = _parse(merged.quiet_start)
    row.quiet_end = _parse(merged.quiet_end)
    db.flush()
    return row


# ---------------------------------------------------------------------------
# Creating alerts (internal: trip flow now, scheduler later)
# ---------------------------------------------------------------------------


def create_alert(
    db: Session,
    user_id: uuid.UUID,
    *,
    alert_type: str,
    level: str,
    title: str,
    body: str,
    member_ids: Sequence[uuid.UUID] = (),
    trip_id: uuid.UUID | None = None,
    dedupe_key: str | None = None,
    action_url: str | None = None,
    ai_written: bool = False,
) -> Alert | None:
    """Create ONE alert for a user. Returns None when an alert with the same dedupe_key
    already exists for that user (INSERT ... ON CONFLICT DO NOTHING: safe under concurrency).

    member_ids and trip_id must belong to the user (ValueError otherwise). Never commits.
    """
    if alert_type not in ALERT_TYPES:
        raise ValueError("unknown alert type")
    if level not in ALERT_LEVELS:
        raise ValueError("unknown alert level")
    title, body = title.strip(), body.strip()
    if not title or len(title) > ALERT_TITLE_MAX_LENGTH:
        raise ValueError(f"title must be 1-{ALERT_TITLE_MAX_LENGTH} characters")
    if not body or len(body) > ALERT_BODY_MAX_LENGTH:
        raise ValueError(f"body must be 1-{ALERT_BODY_MAX_LENGTH} characters")
    if dedupe_key is not None and not (0 < len(dedupe_key) <= ALERT_DEDUPE_KEY_MAX_LENGTH):
        raise ValueError("invalid dedupe_key")
    if action_url is not None and not (
        action_url.startswith("/") and not action_url.startswith("//") and len(action_url) <= ALERT_ACTION_URL_MAX_LENGTH
    ):
        raise ValueError("action_url must be a same-site path")
    members = list(dict.fromkeys(member_ids))
    if len(members) > ALERT_MAX_MEMBER_IDS:
        raise ValueError("too many member_ids")
    if members:
        owned = set(db.execute(
            select(FamilyMember.id).where(FamilyMember.user_id == user_id, FamilyMember.id.in_(members))
        ).scalars())
        if owned != set(members):
            raise ValueError("member_ids must belong to the user")
    if trip_id is not None:
        found = db.execute(select(Trip.id).where(Trip.id == trip_id, Trip.user_id == user_id)).scalar_one_or_none()
        if found is None:
            raise ValueError("trip_id must belong to the user")

    stmt = (
        insert(Alert)
        .values(
            user_id=user_id, type=alert_type, level=level, title=title, body=body,
            member_ids=members, trip_id=trip_id, dedupe_key=dedupe_key,
            action_url=action_url, ai_written=ai_written,
        )
        .on_conflict_do_nothing(constraint=UNIQUE_DEDUPE)
        .returning(Alert.id)
    )
    new_id = db.execute(stmt).scalar_one_or_none()
    if new_id is None:
        return None
    return db.get(Alert, new_id)


def cleanup_old_alerts(db: Session, now: datetime | None = None, retention_days: int = ALERT_RETENTION_DAYS) -> int:
    """Delete alerts older than the retention period (all users). Not scheduled yet (go 12)."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=retention_days)
    return db.execute(delete(Alert).where(Alert.created_at < cutoff)).rowcount or 0


def hashed_key(prefix: str, payload: object) -> str:
    """A stable dedupe key: prefix + SHA-256 of the canonical JSON of the inputs."""
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()
    return f"{prefix}:{digest[:32]}"
