"""Chat assistant service (Phase 3, docs/api-contract-phase3.md).

Every user message creates one agent run (kind 'chat') with the same Supervisor,
specialists and tools as Phase 2. The reply is saved when the run finishes; the client
follows the run over GET /agent/runs/{run_id}/stream and then reloads the conversation.

Owner-scoped everywhere: another user's conversation is "not found" (404).
Limit: CHAT_DAILY_MESSAGE_LIMIT messages per user per UTC day, counted from the user's
chat runs (deleting a conversation does not give messages back).
Transactions: post_message() commits the run and the user message; execute_chat_run()
owns its own session (like agent_runs.execute_run).
"""

import functools
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import anyio.from_thread
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.agents import EventRecorder
from app.ai.agents.chat import ChatInput, run_chat
from app.ai.llm import CHAT_ROLES
from app.core.config import get_settings
from app.models import AgentRun, AgentRunEvent, ChatConversation, ChatMessage, FamilyMember, User
from app.services import advice as advice_service
from app.services import agent_runs, memory, trips
from app.services.travel.models import trip_input

logger = logging.getLogger(__name__)

MAX_CONVERSATIONS_LISTED = 20
HISTORY_MESSAGES = 4  # last messages the agents see (fewer tokens per answer)
TITLE_CHARS = 60
MAX_CONTENT = 4000
ERROR_REPLY = "Sorry, something went wrong while preparing this answer. Please try again in a moment."
AI_OFF_NOTE = "AI is not available right now; showing the risk engine's summary."


class ConversationNotFound(Exception):
    pass


class ChatLimitReached(Exception):
    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("chat limit reached")
        self.retry_after_seconds = retry_after_seconds


# ---------------------------------------------------------------------------
# conversations
# ---------------------------------------------------------------------------


def _title(text: str | None) -> str | None:
    text = " ".join((text or "").split())
    if not text:
        return None
    return text if len(text) <= TITLE_CHARS else text[:TITLE_CHARS - 1].rstrip() + "…"


def create_conversation(db: Session, user: User, title: str | None) -> ChatConversation:
    conv = ChatConversation(user_id=user.id, title=_title(title))
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


def list_conversations(db: Session, user: User) -> list[ChatConversation]:
    stmt = (select(ChatConversation).where(ChatConversation.user_id == user.id)
            .order_by(ChatConversation.updated_at.desc()).limit(MAX_CONVERSATIONS_LISTED))
    return list(db.execute(stmt).scalars())


def get_conversation(db: Session, user: User, conversation_id: uuid.UUID) -> ChatConversation:
    conv = db.execute(select(ChatConversation).where(ChatConversation.id == conversation_id,
                                                     ChatConversation.user_id == user.id)).scalar_one_or_none()
    if conv is None:
        raise ConversationNotFound
    return conv


def delete_conversation(db: Session, user: User, conversation_id: uuid.UUID) -> None:
    db.delete(get_conversation(db, user, conversation_id))
    db.commit()


def messages(db: Session, conv: ChatConversation) -> list[ChatMessage]:
    stmt = select(ChatMessage).where(ChatMessage.conversation_id == conv.id)
    return list(db.execute(stmt.order_by(ChatMessage.created_at, ChatMessage.id)).scalars())


def message_view(m: ChatMessage, names: dict[uuid.UUID, str]) -> dict[str, Any]:
    suggestions = []
    for s in m.memory_suggestions or []:
        mid = uuid.UUID(s["member_id"]) if s.get("member_id") else None
        if mid is not None and mid not in names:
            continue  # the member was deleted since
        suggestions.append({"member_id": mid, "member_name": names.get(mid) if mid else None, "text": s["text"]})
    return {
        "id": m.id, "role": m.role, "content": m.content, "run_id": m.run_id,
        "sources": [{"title": s.get("title"), "publisher": s.get("publisher"), "url": s.get("url")}
                    for s in m.sources or []],
        "web_sources": [{"title": w.get("title"), "url": w.get("url"), "published_date": w.get("published_date")}
                        for w in m.web_sources or []],
        "calendar_suggestions": list(m.calendar_suggestions or []),
        "memory_suggestions": suggestions,
        "created_at": m.created_at,
    }


def conversation_view(db: Session, user: User, conv: ChatConversation) -> dict[str, Any]:
    rows = db.execute(select(FamilyMember.id, FamilyMember.name).where(FamilyMember.user_id == user.id)).all()
    names = {mid: name for mid, name in rows}
    return {"id": conv.id, "title": conv.title, "messages": [message_view(m, names) for m in messages(db, conv)]}


def list_for_export(db: Session, user: User) -> list[dict[str, Any]]:
    convs = db.execute(select(ChatConversation).where(ChatConversation.user_id == user.id)
                       .order_by(ChatConversation.created_at)).scalars()
    return [{"id": c.id, "title": c.title, "created_at": c.created_at, "updated_at": c.updated_at,
             "messages": [message_view(m, {}) | {"memory_suggestions": m.memory_suggestions or []}
                          for m in messages(db, c)]} for c in convs]


# ---------------------------------------------------------------------------
# usage limit
# ---------------------------------------------------------------------------


def _day_start(now: datetime) -> datetime:
    return datetime.combine(now.astimezone(UTC).date(), time.min, tzinfo=UTC)


def usage(db: Session, user: User, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    start = _day_start(now)
    used = db.scalar(select(func.count()).select_from(AgentRun).where(
        AgentRun.user_id == user.id, AgentRun.kind == "chat", AgentRun.started_at >= start)) or 0
    return {"used": used, "limit": get_settings().chat_daily_message_limit, "resets_at": start + timedelta(days=1)}


def web_searches_today(db: Session, user: User, now: datetime) -> int:
    stmt = (select(func.count()).select_from(AgentRunEvent).join(AgentRun, AgentRun.id == AgentRunEvent.run_id)
            .where(AgentRun.user_id == user.id, AgentRunEvent.type == "tool_call",
                   AgentRunEvent.detail == "tool: web_search", AgentRunEvent.ts >= _day_start(now)))
    return db.scalar(stmt) or 0


# ---------------------------------------------------------------------------
# post a message
# ---------------------------------------------------------------------------


def post_message(db: Session, user: User, conv: ChatConversation, content: str) -> tuple[ChatMessage, AgentRun]:
    now = datetime.now(UTC)
    u = usage(db, user, now)
    if u["used"] >= u["limit"]:
        raise ChatLimitReached(max(1, int((u["resets_at"] - now).total_seconds())))
    run = agent_runs.create_run(db, user, "chat")  # committed
    # created_at set here (not now()): one transaction would give every row the same time.
    message = ChatMessage(conversation_id=conv.id, role="user", content=content.strip(), run_id=run.id,
                          created_at=now)
    db.add(message)
    if not conv.title:
        conv.title = _title(content)
    conv.updated_at = now
    db.commit()
    db.refresh(message)
    return message, run


@dataclass
class ChatRunRequest:
    run_id: uuid.UUID
    user_id: uuid.UUID
    conversation_id: uuid.UUID
    message_id: uuid.UUID
    environment: Any
    toolkit: advice_service.AIToolkit


def _current_trip(db: Session, user: User, now: datetime):
    """The user's ongoing or next trip (or None), as a TripInput for the Travel agent."""
    today = now.astimezone(ZoneInfo(user.timezone)).date()
    upcoming = [t for t in trips.list_trips(db, user) if t.end_date >= today]
    if not upcoming:
        return None
    return trip_input(min(upcoming, key=lambda t: (t.start_date, t.created_at)), user.timezone)


def _models(toolkit: advice_service.AIToolkit) -> tuple[dict | None, str | None]:
    if not get_settings().ai_enabled:
        return None, AI_OFF_NOTE
    try:
        return {role: toolkit.model_for(role) for role in CHAT_ROLES}, None
    except Exception as exc:  # noqa: BLE001 - AIUnavailable (no provider): safe template reply
        logger.info("chat: AI not available (%s)", type(exc).__name__)
        return None, AI_OFF_NOTE


def _with_web_links(content: str, web: list[dict]) -> str:
    if not web:
        return content
    lines = [f"- {w['title']}" + (f" ({w['published_date']})" if w.get("published_date") else "") + f": {w['url']}"
             for w in web]
    return content + "\n\nFrom the web:\n" + "\n".join(lines)


def _save_reply(db: Session, conv_id: uuid.UUID, run_id: uuid.UUID, content: str, **extra: Any) -> None:
    db.add(ChatMessage(conversation_id=conv_id, role="assistant", content=content[:MAX_CONTENT], run_id=run_id,
                       created_at=datetime.now(UTC), **extra))
    conv = db.get(ChatConversation, conv_id)
    if conv is not None:
        conv.updated_at = datetime.now(UTC)


def execute_chat_run(req: ChatRunRequest, sessions: agent_runs.SessionFactory, *, raise_errors: bool = False) -> None:
    """Run the agents for one chat message and save the assistant reply. Call from a worker
    thread (background task / the demo): the async graph runs on the event loop."""
    with sessions() as db:
        run = db.get(AgentRun, req.run_id)
        user = db.get(User, req.user_id)
        conv = db.get(ChatConversation, req.conversation_id)
        question = db.get(ChatMessage, req.message_id)
        if run is None or user is None or conv is None or question is None or conv.user_id != user.id \
                or run.user_id != user.id:
            return
        now = datetime.now(UTC)
        recorder = EventRecorder(sink=agent_runs.event_sink(sessions, run.id))
        try:
            ctx = agent_runs.build_context(db, user, "daily", None, req.environment, now, req.toolkit.retriever())
            ctx.trip = _current_trip(db, user, now)
            ctx.web_search = req.toolkit.web_search()
            ctx.web_budget = max(0, get_settings().web_search_daily_limit - web_searches_today(db, user, now))
            run.labels = {label: str(m.id) for label, m in ctx.members.items()}
            history = [{"role": m.role, "content": m.content} for m in messages(db, conv) if m.id != question.id]
            mem = [{"member_id": m.member_id, "text": m.text} for m in memory.list_items(db, user)]
            db.commit()
            models, skip_note = _models(req.toolkit)
            chat = ChatInput(question=question.content, history=history[-HISTORY_MESSAGES:], memory=mem)
            outcome = anyio.from_thread.run(functools.partial(run_chat, ctx, recorder, models, chat,
                                                              skip_note=skip_note))
            _save_reply(
                db, conv.id, run.id, _with_web_links(outcome.content, outcome.web_sources),
                sources=outcome.sources, web_sources=outcome.web_sources,
                calendar_suggestions=outcome.calendar_suggestions,
                memory_suggestions=[{"member_id": str(m["member_id"]) if m["member_id"] else None, "text": m["text"]}
                                    for m in outcome.memory_suggestions],
            )
            run = db.get(AgentRun, req.run_id)
            run.status = outcome.status
            run.plan = outcome.plan
            run.agents_used = outcome.agents_used
            run.tokens_total = outcome.tokens.get("total", 0)
            run.finished_at = datetime.now(UTC)
            db.commit()
        except Exception as exc:
            # PrivacyViolation messages name only the KIND of data found, never the values.
            reason = str(exc) if type(exc).__name__ == "PrivacyViolation" else type(exc).__name__
            logger.warning("chat run %s failed (%s)", req.run_id, reason)
            try:
                db.rollback()
            except Exception:  # noqa: BLE001
                pass
            agent_runs._mark_failed(req.run_id, sessions, recorder)
            try:  # the user still gets an answer to show
                with sessions() as s:
                    _save_reply(s, req.conversation_id, req.run_id, ERROR_REPLY)
                    s.commit()
            except Exception:  # noqa: BLE001
                logger.warning("chat run %s: could not save the error reply", req.run_id)
            if raise_errors:
                raise
