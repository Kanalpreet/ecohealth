"""Phase 3: chat conversations and messages, user-approved memory, agent run kind 'chat'

Written by hand (reviewed against app/models/chat.py, memory.py and agent_run.py).
Row Level Security like every table in public (no policies: the Data API sees nothing).
Deleting a user deletes their conversations, messages and memory (CASCADE); deleting a
member deletes the memory items about that member. A message keeps its text when its
agent run is removed (run_id SET NULL).

Revision ID: a7c3e9f1b2d4
Revises: e4b7c2d9a1f6
Create Date: 2026-12-09 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'a7c3e9f1b2d4'
down_revision: Union[str, Sequence[str], None] = 'e4b7c2d9a1f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON_LIST = sa.text("'[]'::jsonb")


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_constraint(op.f('ck_agent_runs_kind_valid'), 'agent_runs', type_='check')
    op.create_check_constraint(op.f('ck_agent_runs_kind_valid'), 'agent_runs', "kind IN ('daily', 'trip', 'chat')")

    op.create_table('chat_conversations',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('title', sa.String(length=100), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_chat_conversations_user_id_users'),
                            ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_chat_conversations'))
    )
    op.create_index('ix_chat_conversations_user_updated', 'chat_conversations', ['user_id', 'updated_at'])

    op.create_table('chat_messages',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('conversation_id', sa.Uuid(), nullable=False),
    sa.Column('role', sa.String(length=10), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('run_id', sa.Uuid(), nullable=True),
    sa.Column('sources', postgresql.JSONB(astext_type=sa.Text()), server_default=JSON_LIST, nullable=False),
    sa.Column('memory_suggestions', postgresql.JSONB(astext_type=sa.Text()), server_default=JSON_LIST,
              nullable=False),
    sa.Column('web_sources', postgresql.JSONB(astext_type=sa.Text()), server_default=JSON_LIST, nullable=False),
    sa.Column('calendar_suggestions', postgresql.JSONB(astext_type=sa.Text()), server_default=JSON_LIST,
              nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("role IN ('user', 'assistant')", name=op.f('ck_chat_messages_role_valid')),
    sa.CheckConstraint('char_length(content) <= 4000', name=op.f('ck_chat_messages_content_length')),
    sa.ForeignKeyConstraint(['conversation_id'], ['chat_conversations.id'],
                            name=op.f('fk_chat_messages_conversation_id_chat_conversations'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['run_id'], ['agent_runs.id'], name=op.f('fk_chat_messages_run_id_agent_runs'),
                            ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_chat_messages'))
    )
    op.create_index('ix_chat_messages_conversation_created', 'chat_messages', ['conversation_id', 'created_at'])
    op.create_index(op.f('ix_chat_messages_run_id'), 'chat_messages', ['run_id'])

    op.create_table('user_memory',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('member_id', sa.Uuid(), nullable=True),
    sa.Column('text', sa.String(length=200), nullable=False),
    sa.Column('source', sa.String(length=4), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("source IN ('chat', 'user')", name=op.f('ck_user_memory_source_valid')),
    sa.CheckConstraint("char_length(btrim(text)) >= 3", name=op.f('ck_user_memory_text_not_blank')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_user_memory_user_id_users'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['member_id'], ['family_members.id'], name=op.f('fk_user_memory_member_id_family_members'),
                            ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_user_memory'))
    )
    op.create_index('ix_user_memory_user_created', 'user_memory', ['user_id', 'created_at'])
    op.create_index(op.f('ix_user_memory_member_id'), 'user_memory', ['member_id'])

    for table in ('chat_conversations', 'chat_messages', 'user_memory'):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    """Downgrade schema (chat runs are removed so the old kind check holds again)."""
    op.drop_index(op.f('ix_user_memory_member_id'), table_name='user_memory')
    op.drop_index('ix_user_memory_user_created', table_name='user_memory')
    op.drop_table('user_memory')
    op.drop_index(op.f('ix_chat_messages_run_id'), table_name='chat_messages')
    op.drop_index('ix_chat_messages_conversation_created', table_name='chat_messages')
    op.drop_table('chat_messages')
    op.drop_index('ix_chat_conversations_user_updated', table_name='chat_conversations')
    op.drop_table('chat_conversations')
    op.execute("DELETE FROM public.agent_runs WHERE kind = 'chat'")
    op.drop_constraint(op.f('ck_agent_runs_kind_valid'), 'agent_runs', type_='check')
    op.create_check_constraint(op.f('ck_agent_runs_kind_valid'), 'agent_runs', "kind IN ('daily', 'trip')")
