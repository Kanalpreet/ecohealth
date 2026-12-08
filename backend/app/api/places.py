"""GET /places/search (India only) and GET /conditions (Phase 1, docs/api-contract-phase1.md)."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser
from app.api.trips import TravelEnvDep
from app.schemas.health import ConditionRead, PlaceResult
from app.services.climate_profile import conditions_catalog
from app.services.places import MAX_QUERY_LENGTH, MIN_QUERY_LENGTH, search_places

router = APIRouter(tags=["places"])


@router.get("/places/search", response_model=list[PlaceResult])
async def places_search(
    _user: CurrentUser,  # signed-in only: protects the free providers from anonymous load
    environment: TravelEnvDep,
    q: Annotated[str, Query(min_length=MIN_QUERY_LENGTH, max_length=MAX_QUERY_LENGTH)],
) -> list[PlaceResult]:
    """Up to 10 places in India (cities, lakes, passes, hill stations) for home and trip stops."""
    if len(q.strip()) < MIN_QUERY_LENGTH:
        return []
    return [PlaceResult.model_validate(p) for p in await search_places(q, environment)]


@router.get("/conditions", response_model=list[ConditionRead])
def list_conditions() -> list[ConditionRead]:
    """Known climate-sensitive condition codes and the climate factors that affect each."""
    return [ConditionRead.model_validate(c) for c in conditions_catalog()]
