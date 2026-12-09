"""Chat assistant, memory and calendar APIs (Phase 3), see docs/api-contract-phase3.md.

Every chat message starts one agent run (kind 'chat') in the background; the client follows
it with GET /agent/runs/{run_id}/stream and reloads the conversation when it is done.
Owner-scoped: another user's conversation, memory item or member returns 404.
"""

import uuid
from datetime import UTC
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Response, status
from fastapi.responses import JSONResponse

from app.api.advice import NO_MEMBERS, ToolkitDep
from app.api.agent import SessionsDep
from app.api.deps import CurrentUser, DbDep
from app.api.risk import EnvironmentDep, HomeDep
from app.schemas.chat import CalendarEvent, ConversationCreate, MemoryCreate, MessageCreate
from app.services import chat, family, memory

router = APIRouter(prefix="/chat", tags=["chat"])
memory_router = APIRouter(prefix="/memory", tags=["memory"])
calendar_router = APIRouter(prefix="/calendar", tags=["calendar"])

CONVERSATION_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
MEMORY_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory item or member not found")


def _owned(db, user, conversation_id: uuid.UUID):
    try:
        return chat.get_conversation(db, user, conversation_id)
    except chat.ConversationNotFound:
        raise CONVERSATION_NOT_FOUND from None


# ---------------------------------------------------------------------------
# chat
# ---------------------------------------------------------------------------


@router.post("/conversations", status_code=status.HTTP_201_CREATED)
def create_conversation(user: CurrentUser, db: DbDep, body: ConversationCreate | None = None) -> dict[str, Any]:
    conv = chat.create_conversation(db, user, body.title if body else None)
    return {"id": conv.id, "title": conv.title, "created_at": conv.created_at}


@router.get("/conversations")
def list_conversations(user: CurrentUser, db: DbDep) -> list[dict[str, Any]]:
    return [{"id": c.id, "title": c.title, "updated_at": c.updated_at} for c in chat.list_conversations(db, user)]


@router.get("/conversations/{conversation_id}")
def read_conversation(conversation_id: uuid.UUID, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    return chat.conversation_view(db, user, _owned(db, user, conversation_id))


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conversation_id: uuid.UUID, user: CurrentUser, db: DbDep) -> Response:
    _owned(db, user, conversation_id)
    chat.delete_conversation(db, user, conversation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/conversations/{conversation_id}/messages", status_code=status.HTTP_202_ACCEPTED)
def post_message(conversation_id: uuid.UUID, body: MessageCreate, user: CurrentUser, db: DbDep, home: HomeDep,
                 environment: EnvironmentDep, toolkit: ToolkitDep, sessions: SessionsDep,
                 background: BackgroundTasks) -> JSONResponse:
    """202 {message_id, run_id}. The reply is saved when the run finishes (429 over the daily limit,
    409 without a home location, 404 without family members)."""
    conv = _owned(db, user, conversation_id)
    if not family.list_members(db, user):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NO_MEMBERS)
    try:
        message, run = chat.post_message(db, user, conv, body.content)
    except chat.ChatLimitReached as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail="Daily chat limit reached. Please try again tomorrow.",
                            headers={"Retry-After": str(exc.retry_after_seconds)}) from None
    request = chat.ChatRunRequest(run_id=run.id, user_id=user.id, conversation_id=conv.id, message_id=message.id,
                                  environment=environment, toolkit=toolkit)
    background.add_task(chat.execute_chat_run, request, sessions)
    return JSONResponse({"message_id": str(message.id), "run_id": str(run.id)}, status_code=status.HTTP_202_ACCEPTED)


@router.get("/usage")
def chat_usage(user: CurrentUser, db: DbDep) -> dict[str, Any]:
    return chat.usage(db, user)


# ---------------------------------------------------------------------------
# memory (user-approved only)
# ---------------------------------------------------------------------------


@memory_router.get("")
def list_memory(user: CurrentUser, db: DbDep) -> list[dict[str, Any]]:
    return memory.list_views(db, user)


@memory_router.post("", status_code=status.HTTP_201_CREATED)
def create_memory(body: MemoryCreate, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    try:
        return memory.create(db, user, body.member_id, body.text, body.source)
    except memory.MemoryNotFound:
        raise MEMORY_NOT_FOUND from None
    except memory.MemoryLimitReached:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"You can keep at most {memory.MAX_MEMORY_PER_USER} memory items.") from None
    except memory.MemoryTextRejected:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail="Memory is for preferences, routines and habits. Add health conditions "
                                   "to the member's profile instead.") from None


@memory_router.delete("/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_memory(memory_id: uuid.UUID, user: CurrentUser, db: DbDep) -> Response:
    try:
        memory.delete(db, user, memory_id)
    except memory.MemoryNotFound:
        raise MEMORY_NOT_FOUND from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# calendar (.ics download; nothing is sent to any calendar service)
# ---------------------------------------------------------------------------


def _ics_text(value: str) -> str:
    return (value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", ""))


def _ics_time(value) -> str:
    return value.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def build_ics(event: CalendarEvent, now) -> str:
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//EcoHealth//Chat assistant//EN", "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH", "BEGIN:VEVENT", f"UID:{uuid.uuid4()}@ecohealth", f"DTSTAMP:{_ics_time(now)}",
        f"DTSTART:{_ics_time(event.start)}", f"DTEND:{_ics_time(event.end)}", f"SUMMARY:{_ics_text(event.title)}",
    ]
    if event.note:
        lines.append(f"DESCRIPTION:{_ics_text(event.note)}")
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(lines) + "\r\n"


@calendar_router.post("/ics")
def calendar_ics(body: CalendarEvent, user: CurrentUser) -> Response:
    from datetime import datetime

    return Response(content=build_ics(body, datetime.now(UTC)), media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="ecohealth-event.ics"'})
