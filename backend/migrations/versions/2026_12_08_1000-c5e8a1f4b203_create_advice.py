"""create advice

Written by hand (reviewed against app/models/advice.py). Row Level Security like every
table in public. See docs/api-contract-advice.md.

Revision ID: c5e8a1f4b203
Revises: b7d41e9a2c55
Create Date: 2026-12-08 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'c5e8a1f4b203'
down_revision: Union[str, Sequence[str], None] = 'b7d41e9a2c55'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('advice',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('scope', sa.String(length=8), nullable=False),
    sa.Column('trip_id', sa.Uuid(), nullable=True),
    sa.Column('for_date', sa.Date(), nullable=False),
    sa.Column('content', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('source', sa.String(length=8), nullable=False),
    sa.Column('model', sa.String(length=120), nullable=True),
    sa.Column('refresh_count', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('useful', sa.Boolean(), nullable=True),
    sa.Column('feedback_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("scope IN ('daily', 'trip')", name=op.f('ck_advice_scope_valid')),
    sa.CheckConstraint("source IN ('ai', 'template')", name=op.f('ck_advice_source_valid')),
    sa.CheckConstraint("scope = 'trip' OR trip_id IS NULL", name=op.f('ck_advice_daily_has_no_trip')),
    sa.CheckConstraint('(useful IS NULL) = (feedback_at IS NULL)', name=op.f('ck_advice_feedback_together')),
    sa.CheckConstraint('refresh_count >= 0', name=op.f('ck_advice_refresh_count_not_negative')),
    sa.ForeignKeyConstraint(['trip_id'], ['trips.id'], name=op.f('fk_advice_trip_id_trips'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_advice_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_advice'))
    )
    op.create_index(op.f('ix_advice_user_id'), 'advice', ['user_id'], unique=False)
    op.create_index(op.f('ix_advice_trip_id'), 'advice', ['trip_id'], unique=False)
    op.create_index('uq_advice_daily', 'advice', ['user_id', 'for_date'], unique=True,
                    postgresql_where=sa.text("scope = 'daily'"))
    op.create_index('uq_advice_trip', 'advice', ['user_id', 'trip_id', 'for_date'], unique=True,
                    postgresql_where=sa.text("scope = 'trip' AND trip_id IS NOT NULL"))

    # Supabase Data API protection (no policies), like every table in public.
    op.execute("ALTER TABLE public.advice ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('uq_advice_trip', table_name='advice')
    op.drop_index('uq_advice_daily', table_name='advice')
    op.drop_index(op.f('ix_advice_trip_id'), table_name='advice')
    op.drop_index(op.f('ix_advice_user_id'), table_name='advice')
    op.drop_table('advice')
