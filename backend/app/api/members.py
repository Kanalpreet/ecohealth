"""/members and /members/{member_id}/routines: CRUD scoped to the current user.

Another user's member or routine returns 404, exactly like a missing one.
"""

import logging
import uuid

import anyio.from_thread
from fastapi import APIRouter, HTTPException, Response, status

from app.api.deps import CurrentUser, DbDep
from app.models import FamilyMember, User
from app.schemas.family_member import AcceptSuggestions, FamilyMemberCreate, FamilyMemberRead, FamilyMemberUpdate
from app.schemas.health import ClimateProfile
from app.schemas.routine import RoutineCreate, RoutineRead, RoutineUpdate
from app.services import family
from app.services.climate_profile import climate_profile
from app.services.family import LimitReachedError, NotFoundError, SelfMemberError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/members", tags=["members"])

_MEMBER_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
_ROUTINE_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Routine not found")


def owned_member(db: DbDep, user: User, member_id: uuid.UUID) -> FamilyMember:
    try:
        return family.get_member(db, user, member_id)
    except NotFoundError:
        raise _MEMBER_NOT_FOUND from None


def _conflict(exc: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


def refresh_suggestions(db: DbDep, user: User, member: FamilyMember) -> None:
    """After health_notes changed: one fast LLM call fills condition_suggestions.
    Never fails the request (the notes are already committed)."""
    if not member.health_notes:
        return
    from app.ai.conditions import suggest_conditions  # LLM SDKs load only when needed

    async def run() -> list[dict]:
        return await suggest_conditions(
            member.health_notes, member=member, account_name=user.name,
            secrets=[user.id, user.email, user.home_lat, user.home_lon], existing=member.conditions,
        )

    try:
        member.condition_suggestions = anyio.from_thread.run(run)
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("Condition suggestion step failed: %s", type(exc).__name__)
    db.refresh(member)


# ---- members ----


@router.get("", response_model=list[FamilyMemberRead])
def list_members(user: CurrentUser, db: DbDep) -> list[FamilyMemberRead]:
    if family.ensure_self_member(db, user):  # the self member always exists, listed first
        db.commit()
    return [FamilyMemberRead.model_validate(m) for m in family.list_members(db, user)]


@router.post("", response_model=FamilyMemberRead, status_code=status.HTTP_201_CREATED)
def create_member(body: FamilyMemberCreate, user: CurrentUser, db: DbDep) -> FamilyMemberRead:
    try:
        member = family.create_member(db, user, body.model_dump())
    except (LimitReachedError, SelfMemberError) as exc:
        raise _conflict(exc) from None
    db.commit()
    db.refresh(member)
    if member.health_notes:
        refresh_suggestions(db, user, member)
    return FamilyMemberRead.model_validate(member)


@router.get("/{member_id}", response_model=FamilyMemberRead)
def read_member(member_id: uuid.UUID, user: CurrentUser, db: DbDep) -> FamilyMemberRead:
    return FamilyMemberRead.model_validate(owned_member(db, user, member_id))


@router.patch("/{member_id}", response_model=FamilyMemberRead)
def update_member(member_id: uuid.UUID, body: FamilyMemberUpdate, user: CurrentUser, db: DbDep) -> FamilyMemberRead:
    member = owned_member(db, user, member_id)
    changes = body.model_dump(exclude_unset=True)
    try:
        family.update_member(db, member, changes)
    except SelfMemberError as exc:
        raise _conflict(exc) from None
    db.commit()
    db.refresh(member)
    if "condition_suggestions" in changes:  # set by update_member when the notes changed
        refresh_suggestions(db, user, member)
    return FamilyMemberRead.model_validate(member)


@router.delete("/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_member(member_id: uuid.UUID, user: CurrentUser, db: DbDep) -> Response:
    try:
        family.delete_member(db, owned_member(db, user, member_id))
    except SelfMemberError as exc:
        raise _conflict(exc) from None
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{member_id}/condition-suggestions/accept", response_model=FamilyMemberRead)
def accept_condition_suggestions(
    member_id: uuid.UUID, body: AcceptSuggestions, user: CurrentUser, db: DbDep
) -> FamilyMemberRead:
    """Add the accepted suggested codes to conditions and remove them from the suggestions."""
    member = owned_member(db, user, member_id)
    family.accept_suggestions(db, member, body.codes)
    db.commit()
    db.refresh(member)
    return FamilyMemberRead.model_validate(member)


@router.get("/{member_id}/climate-profile", response_model=ClimateProfile)
def read_climate_profile(member_id: uuid.UUID, user: CurrentUser, db: DbDep) -> ClimateProfile:
    return ClimateProfile.model_validate(climate_profile(owned_member(db, user, member_id)))


# ---- routines ----


@router.get("/{member_id}/routines", response_model=list[RoutineRead])
def list_routines(member_id: uuid.UUID, user: CurrentUser, db: DbDep) -> list[RoutineRead]:
    member = owned_member(db, user, member_id)
    return [RoutineRead.model_validate(r) for r in family.list_routines(db, member)]


@router.post("/{member_id}/routines", response_model=RoutineRead, status_code=status.HTTP_201_CREATED)
def create_routine(member_id: uuid.UUID, body: RoutineCreate, user: CurrentUser, db: DbDep) -> RoutineRead:
    member = owned_member(db, user, member_id)
    try:
        routine = family.create_routine(db, member, body.model_dump())
    except LimitReachedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    db.commit()
    db.refresh(routine)
    return RoutineRead.model_validate(routine)


def owned_routine(db: DbDep, user: User, member_id: uuid.UUID, routine_id: uuid.UUID):
    try:
        return family.get_routine(db, user, member_id, routine_id)
    except NotFoundError:
        raise _ROUTINE_NOT_FOUND from None


@router.get("/{member_id}/routines/{routine_id}", response_model=RoutineRead)
def read_routine(member_id: uuid.UUID, routine_id: uuid.UUID, user: CurrentUser, db: DbDep) -> RoutineRead:
    return RoutineRead.model_validate(owned_routine(db, user, member_id, routine_id))


@router.patch("/{member_id}/routines/{routine_id}", response_model=RoutineRead)
def update_routine(
    member_id: uuid.UUID, routine_id: uuid.UUID, body: RoutineUpdate, user: CurrentUser, db: DbDep
) -> RoutineRead:
    routine = owned_routine(db, user, member_id, routine_id)
    family.update_routine(db, routine, body.model_dump(exclude_unset=True))
    db.commit()
    db.refresh(routine)
    return RoutineRead.model_validate(routine)


@router.delete("/{member_id}/routines/{routine_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_routine(member_id: uuid.UUID, routine_id: uuid.UUID, user: CurrentUser, db: DbDep) -> Response:
    db.delete(owned_routine(db, user, member_id, routine_id))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
