"""User-approved memory (Phase 3). Owner-scoped: another user's item or member is "not found"."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.agents.chat import memory_text_allowed
from app.models import FamilyMember, User, UserMemory

MAX_MEMORY_PER_USER = 50


class MemoryNotFound(Exception):
    pass


class MemoryLimitReached(Exception):
    pass


class MemoryTextRejected(Exception):
    """Health conditions belong in the member profile; unsafe text is refused."""


def _names(db: Session, user: User) -> dict[uuid.UUID, str]:
    rows = db.execute(select(FamilyMember.id, FamilyMember.name).where(FamilyMember.user_id == user.id)).all()
    return {mid: name for mid, name in rows}


def view(item: UserMemory, names: dict[uuid.UUID, str]) -> dict:
    return {"id": item.id, "member_id": item.member_id,
            "member_name": names.get(item.member_id) if item.member_id else None,
            "text": item.text, "source": item.source, "created_at": item.created_at}


def list_items(db: Session, user: User) -> list[UserMemory]:
    stmt = select(UserMemory).where(UserMemory.user_id == user.id).order_by(UserMemory.created_at.desc())
    return list(db.execute(stmt).scalars())


def list_views(db: Session, user: User) -> list[dict]:
    names = _names(db, user)
    return [view(m, names) for m in list_items(db, user)]


def create(db: Session, user: User, member_id: uuid.UUID | None, text: str, source: str = "user") -> dict:
    text = " ".join(text.split())
    if not memory_text_allowed(text):
        raise MemoryTextRejected
    names = _names(db, user)
    if member_id is not None and member_id not in names:
        raise MemoryNotFound  # someone else's member (or none) -> 404
    count = db.scalar(select(func.count()).select_from(UserMemory).where(UserMemory.user_id == user.id))
    if count >= MAX_MEMORY_PER_USER:
        raise MemoryLimitReached
    item = UserMemory(user_id=user.id, member_id=member_id, text=text, source=source)
    db.add(item)
    db.commit()
    db.refresh(item)
    return view(item, names)


def delete(db: Session, user: User, memory_id: uuid.UUID) -> None:
    item = db.execute(select(UserMemory).where(UserMemory.id == memory_id, UserMemory.user_id == user.id)
                      ).scalar_one_or_none()
    if item is None:
        raise MemoryNotFound
    db.delete(item)
    db.commit()
