"""create agent_runs, agent_run_events, advice.run_id (Phase 2)

Written by hand (reviewed against app/models/agent_run.py and advice.py). Row Level
Security like every table in public (no policies: the Data API sees nothing). The
function cleanup_agent_run_events() deletes events older than 30 days; it is not
callable through the Data API (EXECUTE revoked from PUBLIC, anon and authenticated).

Revision ID: e4b7c2d9a1f6
Revises: d9a3e6b1f7c2
Create Date: 2026-12-09 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'e4b7c2d9a1f6'
down_revision: Union[str, Sequence[str], None] = 'd9a3e6b1f7c2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

EVENT_TYPES = "'plan', 'tool_call', 'tool_result', 'handoff', 'review', 'revise', 'final', 'error'"


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('agent_runs',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('kind', sa.String(length=8), nullable=False),
    sa.Column('trip_id', sa.Uuid(), nullable=True),
    sa.Column('status', sa.String(length=10), server_default=sa.text("'running'"), nullable=False),
    sa.Column('plan', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('agents_used', postgresql.ARRAY(sa.String(length=30)), server_default=sa.text("'{}'"), nullable=False),
    sa.Column('labels', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('tokens_total', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("kind IN ('daily', 'trip')", name=op.f('ck_agent_runs_kind_valid')),
    sa.CheckConstraint("status IN ('running', 'done', 'fallback', 'failed')", name=op.f('ck_agent_runs_status_valid')),
    sa.CheckConstraint("kind = 'trip' OR trip_id IS NULL", name=op.f('ck_agent_runs_daily_has_no_trip')),
    sa.CheckConstraint('tokens_total >= 0', name=op.f('ck_agent_runs_tokens_not_negative')),
    sa.ForeignKeyConstraint(['trip_id'], ['trips.id'], name=op.f('fk_agent_runs_trip_id_trips'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_agent_runs_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_agent_runs'))
    )
    op.create_index('ix_agent_runs_user_started', 'agent_runs', ['user_id', 'started_at'], unique=False)
    op.create_index(op.f('ix_agent_runs_trip_id'), 'agent_runs', ['trip_id'], unique=False)

    op.create_table('agent_run_events',
    sa.Column('run_id', sa.Uuid(), nullable=False),
    sa.Column('seq', sa.Integer(), nullable=False),
    sa.Column('ts', sa.DateTime(timezone=True), nullable=False),
    sa.Column('agent', sa.String(length=30), nullable=False),
    sa.Column('type', sa.String(length=12), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('detail', sa.Text(), nullable=True),
    sa.Column('duration_ms', sa.Integer(), nullable=True),
    sa.CheckConstraint(f"type IN ({EVENT_TYPES})", name=op.f('ck_agent_run_events_type_valid')),
    sa.CheckConstraint('seq >= 1', name=op.f('ck_agent_run_events_seq_positive')),
    sa.ForeignKeyConstraint(['run_id'], ['agent_runs.id'], name=op.f('fk_agent_run_events_run_id_agent_runs'),
                            ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('run_id', 'seq', name=op.f('pk_agent_run_events'))
    )
    op.create_index(op.f('ix_agent_run_events_ts'), 'agent_run_events', ['ts'], unique=False)

    op.add_column('advice', sa.Column('run_id', sa.Uuid(), nullable=True))
    op.create_foreign_key(op.f('fk_advice_run_id_agent_runs'), 'advice', 'agent_runs', ['run_id'], ['id'],
                          ondelete='SET NULL')
    op.create_index(op.f('ix_advice_run_id'), 'advice', ['run_id'], unique=False)

    op.execute("ALTER TABLE public.agent_runs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.agent_run_events ENABLE ROW LEVEL SECURITY")

    op.execute("""
        CREATE OR REPLACE FUNCTION public.cleanup_agent_run_events() RETURNS integer
        LANGUAGE sql SET search_path = public AS $$
            WITH gone AS (
                DELETE FROM public.agent_run_events WHERE ts < now() - interval '30 days' RETURNING 1
            )
            SELECT count(*)::integer FROM gone
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.cleanup_agent_run_events() FROM PUBLIC")
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                REVOKE ALL ON FUNCTION public.cleanup_agent_run_events() FROM anon;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                REVOKE ALL ON FUNCTION public.cleanup_agent_run_events() FROM authenticated;
            END IF;
        END $$
    """)


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP FUNCTION IF EXISTS public.cleanup_agent_run_events()")
    op.drop_index(op.f('ix_advice_run_id'), table_name='advice')
    op.drop_constraint(op.f('fk_advice_run_id_agent_runs'), 'advice', type_='foreignkey')
    op.drop_column('advice', 'run_id')
    op.drop_index(op.f('ix_agent_run_events_ts'), table_name='agent_run_events')
    op.drop_table('agent_run_events')
    op.drop_index(op.f('ix_agent_runs_trip_id'), table_name='agent_runs')
    op.drop_index('ix_agent_runs_user_started', table_name='agent_runs')
    op.drop_table('agent_runs')
