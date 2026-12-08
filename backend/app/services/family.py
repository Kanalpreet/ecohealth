"""Members and routines, ALWAYS scoped to their owner (IDOR protection, design.md §5).

Functions never commit; the API layer owns the transaction.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.constants import MAX_CONDITIONS
from app.models import FamilyMember, Routine, User

MAX_MEMBERS_PER_USER = 10
MAX_ROUTINES_PER_MEMBER = 20


class NotFoundError(Exception):
    """Missing OR owned by someone else: callers return the same 404 for both."""


class LimitReachedError(Exception):
    pass


class SelfMemberError(Exception):
    """Not allowed on your own profile (delete it, change its relation)."""


# ---- members ----


def list_members(db: Session, user: User, with_routines: bool = False) -> list[FamilyMember]:
    # Your own profile (the self member) first, then in the order they were added.
    stmt = (
        select(FamilyMember)
        .where(FamilyMember.user_id == user.id)
        .order_by(FamilyMember.is_self.desc(), FamilyMember.created_at, FamilyMember.id)
    )
    if with_routines:
        stmt = stmt.options(selectinload(FamilyMember.routines))
    return list(db.execute(stmt).scalars())


def get_member(db: Session, user: User, member_id: uuid.UUID, with_routines: bool = False) -> FamilyMember:
    stmt = select(FamilyMember).where(FamilyMember.id == member_id, FamilyMember.user_id == user.id)
    if with_routines:
        stmt = stmt.options(selectinload(FamilyMember.routines))
    member = db.execute(stmt).scalar_one_or_none()
    if member is None:
        raise NotFoundError
    return member


def get_self_member(db: Session, user: User) -> FamilyMember | None:
    stmt = select(FamilyMember).where(FamilyMember.user_id == user.id, FamilyMember.is_self.is_(True))
    return db.execute(stmt).scalar_one_or_none()


def create_self_member(db: Session, user: User, age: int | None = None) -> FamilyMember:
    """Your own profile: created at registration from the account name (edited like any member)."""
    member = FamilyMember(user_id=user.id, name=user.name, age=age, relation="self", is_self=True)
    db.add(member)
    db.flush()
    return member


def ensure_self_member(db: Session, user: User) -> bool:
    """Create the self member if it is missing. Returns True if one was created (caller commits).

    A savepoint protects the caller's transaction if a concurrent request created it first
    (the partial unique index uq_family_members_one_self rejects the second insert).
    """
    if get_self_member(db, user) is not None:
        return False
    try:
        with db.begin_nested():
            create_self_member(db, user)
    except IntegrityError:
        return False
    return True


def create_member(db: Session, user: User, data: dict) -> FamilyMember:
    if data.get("relation") == "self":
        # Only when the user has no self member yet (normally created at registration).
        if get_self_member(db, user) is not None:
            raise SelfMemberError("You already have your own profile (relation \"self\")")
        member = FamilyMember(user_id=user.id, **data, is_self=True)
        db.add(member)
        db.flush()
        return member
    # The self member does not count towards the limit of family members.
    count = db.execute(
        select(func.count()).select_from(FamilyMember)
        .where(FamilyMember.user_id == user.id, FamilyMember.is_self.is_(False))
    ).scalar_one()
    if count >= MAX_MEMBERS_PER_USER:
        raise LimitReachedError(f"A maximum of {MAX_MEMBERS_PER_USER} family members is allowed")
    member = FamilyMember(user_id=user.id, **data)
    db.add(member)
    db.flush()
    return member


def update_member(db: Session, member: FamilyMember, changes: dict) -> FamilyMember:
    if member.is_self and changes.get("relation", "self") != "self":
        raise SelfMemberError("The relation of your own profile cannot be changed")
    if "health_notes" in changes:
        changes["health_notes"] = changes["health_notes"] or None
        if changes["health_notes"] != member.health_notes:
            changes["condition_suggestions"] = []  # refilled by the suggestion step
    for field, value in changes.items():
        setattr(member, field, value)
    db.flush()
    return member


def delete_member(db: Session, member: FamilyMember) -> None:
    if member.is_self:
        raise SelfMemberError("Your own profile cannot be deleted (delete the account instead)")
    db.delete(member)  # routines cascade in PostgreSQL


def accept_suggestions(db: Session, member: FamilyMember, codes: list[str]) -> FamilyMember:
    """Add the accepted suggested codes to conditions; drop them from the suggestions.
    Codes that were not suggested are ignored."""
    suggested = {s.get("code") for s in member.condition_suggestions or []}
    accepted = [c for c in codes if c in suggested]
    member.conditions = list(dict.fromkeys([*member.conditions, *accepted]))[:MAX_CONDITIONS]
    member.condition_suggestions = [s for s in member.condition_suggestions or [] if s.get("code") not in accepted]
    db.flush()
    return member


# ---- routines ----


def list_routines(db: Session, member: FamilyMember) -> list[Routine]:
    stmt = select(Routine).where(Routine.member_id == member.id).order_by(Routine.start_time)
    return list(db.execute(stmt).scalars())


def get_routine(db: Session, user: User, member_id: uuid.UUID, routine_id: uuid.UUID) -> Routine:
    stmt = (
        select(Routine)
        .join(FamilyMember, Routine.member_id == FamilyMember.id)
        .where(Routine.id == routine_id, Routine.member_id == member_id, FamilyMember.user_id == user.id)
    )
    routine = db.execute(stmt).scalar_one_or_none()
    if routine is None:
        raise NotFoundError
    return routine


def create_routine(db: Session, member: FamilyMember, data: dict) -> Routine:
    count = db.execute(select(func.count()).select_from(Routine).where(Routine.member_id == member.id)).scalar_one()
    if count >= MAX_ROUTINES_PER_MEMBER:
        raise LimitReachedError(f"A maximum of {MAX_ROUTINES_PER_MEMBER} routines per member is allowed")
    routine = Routine(member_id=member.id, **data)
    db.add(routine)
    db.flush()
    return routine


def update_routine(db: Session, routine: Routine, changes: dict) -> Routine:
    for field, value in changes.items():
        setattr(routine, field, value)
    db.flush()
    return routine
