"""ORM models. Importing this package registers every table on Base.metadata
(Alembic will import it to discover the schema)."""

from app.models.advice import Advice
from app.models.agent_run import AgentRun, AgentRunEvent
from app.models.ai_usage import AiUsageDaily
from app.models.alert import Alert, UserAlertSettings
from app.models.env_cache import EnvCache
from app.models.family_member import FamilyMember
from app.models.refresh_token import RefreshToken
from app.models.routine import Routine
from app.models.trip import Trip, TripStop, trip_members
from app.models.user import User

__all__ = [
    "Advice",
    "AgentRun",
    "AgentRunEvent",
    "AiUsageDaily",
    "Alert",
    "EnvCache", "FamilyMember", "RefreshToken", "Routine", "Trip", "TripStop", "User",
    "UserAlertSettings",
    "trip_members",
]
