"""ORM models. Importing this package registers every table on Base.metadata
(Alembic will import it to discover the schema)."""

from app.models.advice import Advice
from app.models.agent_run import AgentRun, AgentRunEvent
from app.models.ai_usage import AiUsageDaily
from app.models.alert import Alert, UserAlertSettings
from app.models.chat import ChatConversation, ChatMessage
from app.models.env_cache import EnvCache
from app.models.family_member import FamilyMember
from app.models.memory import UserMemory
from app.models.push import PushSubscription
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
    "ChatConversation",
    "ChatMessage",
    "EnvCache", "FamilyMember", "RefreshToken", "Routine", "Trip", "TripStop", "User",
    "UserAlertSettings",
    "PushSubscription",
    "UserMemory",
    "trip_members",
]
