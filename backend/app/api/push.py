"""/push: browser web push subscriptions of the current user (Phase 4).

GET /push/public-key -> {key}: the VAPID public key (the browser's applicationServerKey).
POST /push/subscribe {endpoint, keys: {p256dh, auth}} -> 201
DELETE /push/subscribe {endpoint} -> 204 (also when it was not subscribed: idempotent)
Pushes are sent only while the user's browser_push alert setting is on.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, StringConstraints

from app.api.deps import CurrentUser, DbDep, SettingsDep
from app.models.push import PUSH_AUTH_MAX_LENGTH, PUSH_ENDPOINT_MAX_LENGTH, PUSH_P256DH_MAX_LENGTH
from app.schemas.common import InputSchema
from app.services.proactive import push

router = APIRouter(prefix="/push", tags=["push"])

Endpoint = Annotated[str, StringConstraints(pattern=r"^https://\S+$", max_length=PUSH_ENDPOINT_MAX_LENGTH)]
B64 = r"^[A-Za-z0-9_\-=]+$"


class PushKeys(InputSchema):
    p256dh: Annotated[str, StringConstraints(pattern=B64, min_length=20, max_length=PUSH_P256DH_MAX_LENGTH)]
    auth: Annotated[str, StringConstraints(pattern=B64, min_length=8, max_length=PUSH_AUTH_MAX_LENGTH)]


class PushSubscribe(InputSchema):
    endpoint: Endpoint
    keys: PushKeys
    # Sent by the browser's PushSubscription.toJSON(); accepted and ignored.
    expirationTime: int | None = None  # noqa: N815


class PushUnsubscribe(InputSchema):
    endpoint: Endpoint


class PublicKey(BaseModel):
    key: str


class Subscribed(BaseModel):
    subscribed: bool


@router.get("/public-key", response_model=PublicKey)
def public_key(user: CurrentUser, settings: SettingsDep) -> PublicKey:
    if not push.configured(settings):
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Web push is not configured")
    return PublicKey(key=settings.vapid_public_key)


@router.post("/subscribe", response_model=Subscribed, status_code=status.HTTP_201_CREATED)
def subscribe(body: PushSubscribe, user: CurrentUser, db: DbDep) -> Subscribed:
    push.subscribe(db, user, body.endpoint, body.keys.p256dh, body.keys.auth)
    db.commit()
    return Subscribed(subscribed=True)


@router.delete("/subscribe", status_code=status.HTTP_204_NO_CONTENT)
def unsubscribe(body: PushUnsubscribe, user: CurrentUser, db: DbDep) -> Response:
    push.unsubscribe(db, user, body.endpoint)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
