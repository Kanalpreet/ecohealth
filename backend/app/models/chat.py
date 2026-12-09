"""Chat assistant (Phase 3, docs/api-contract-phase3.md).

A conversation belongs to one user; its messages are the user's questions and the
assistant's replies. Every assistant reply comes from one agent run (kind 'chat'), so the
reply links to its trace. Assistant text is stored with the owner's real member names
(mapped back from labels in code after the run); names never go to an LLM.
Deleting the user deletes their conversations and messages (CASCADE).
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

JSON_LIST = text("'[]'::jsonb")


class ChatConversation(Base):
    __tablename__ = "chat_conversations"
    __table_args__ = (Index("ix_chat_conversations_user_updated", "user_id", "updated_at"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid())
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="role_valid"),
        CheckConstraint("char_length(content) <= 4000", name="content_length"),
        Index("ix_chat_messages_conversation_created", "conversation_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid())
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chat_conversations.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(10))
    content: Mapped[str] = mapped_column(Text)
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"), index=True)
    sources: Mapped[list] = mapped_column(JSONB, default=list, server_default=JSON_LIST)  # approved sources
    memory_suggestions: Mapped[list] = mapped_column(JSONB, default=list, server_default=JSON_LIST)
    web_sources: Mapped[list] = mapped_column(JSONB, default=list, server_default=JSON_LIST)  # "From the web"
    calendar_suggestions: Mapped[list] = mapped_column(JSONB, default=list, server_default=JSON_LIST)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
