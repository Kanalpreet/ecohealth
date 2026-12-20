"""Browser web push (VAPID, pywebpush). Phase 4, docs/api-contract-phase4.md.

Subscriptions are scoped to their owner. A push that the push service answers with
404/410 (the browser unsubscribed) removes that subscription. Nothing secret is logged:
never an endpoint, key or payload.
"""

import json
import logging
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import PushSubscription, User

logger = logging.getLogger(__name__)
PUSH_TTL_SECONDS = 3 * 3600  # an hourly alert is useless after a few hours
GONE = (404, 410)


@dataclass(frozen=True)
class Subscription:
    endpoint: str
    p256dh: str
    auth: str


def configured(settings: Settings) -> bool:
    return bool(settings.vapid_public_key and settings.vapid_private_key)


def subscribe(db: Session, user: User, endpoint: str, p256dh: str, auth: str) -> PushSubscription:
    """Upsert by endpoint: the same browser subscribing again belongs to the current user."""
    row = db.execute(select(PushSubscription).where(PushSubscription.endpoint == endpoint)).scalar_one_or_none()
    if row is None:
        row = PushSubscription(user_id=user.id, endpoint=endpoint, p256dh=p256dh, auth=auth)
        db.add(row)
    else:
        row.user_id, row.p256dh, row.auth = user.id, p256dh, auth
    db.flush()
    return row


def unsubscribe(db: Session, user: User, endpoint: str) -> bool:
    result = db.execute(delete(PushSubscription).where(PushSubscription.user_id == user.id,
                                                       PushSubscription.endpoint == endpoint))
    return bool(result.rowcount)


def user_subscriptions(db: Session, user_id) -> list[Subscription]:
    rows = db.execute(select(PushSubscription).where(PushSubscription.user_id == user_id)).scalars()
    return [Subscription(r.endpoint, r.p256dh, r.auth) for r in rows]


def send(settings: Settings, sub: Subscription, title: str, body: str, url: str | None) -> str:
    """Send one notification (blocking: call it in a thread). Returns sent | gone | failed."""
    from pywebpush import WebPushException, webpush

    payload = json.dumps({"title": title, "body": body, "url": url or "/alerts"})
    try:
        webpush(
            subscription_info={"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
            data=payload,
            vapid_private_key=settings.vapid_private_key.get_secret_value(),
            vapid_claims={"sub": settings.vapid_subject},
            ttl=PUSH_TTL_SECONDS,
            timeout=10,
        )
        return "sent"
    except WebPushException as exc:
        status = getattr(exc.response, "status_code", None)
        if status in GONE:
            return "gone"
        logger.warning("web push failed (status %s)", status)
        return "failed"
    except Exception as exc:  # network errors etc.: never fail the job
        logger.warning("web push failed (%s)", type(exc).__name__)
        return "failed"


def remove_endpoints(db: Session, endpoints: list[str]) -> int:
    if not endpoints:
        return 0
    return db.execute(delete(PushSubscription).where(PushSubscription.endpoint.in_(endpoints))).rowcount or 0
