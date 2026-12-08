"""create ai_usage_daily

Written by hand (reviewed against app/models/ai_usage.py); updated_at trigger (existing
public.set_updated_at()) and Row Level Security like every table in public.
See docs/ai.md "Usage limits".

Revision ID: b7d41e9a2c55
Revises: f42b83f683ab
Create Date: 2026-11-29 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'b7d41e9a2c55'
down_revision: Union[str, Sequence[str], None] = 'f42b83f683ab'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('ai_usage_daily',
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('runs', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('runs >= 0', name=op.f('ck_ai_usage_daily_runs_not_negative')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_ai_usage_daily_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('day', 'user_id', name=op.f('pk_ai_usage_daily'))
    )
    op.create_index(op.f('ix_ai_usage_daily_user_id'), 'ai_usage_daily', ['user_id'], unique=False)

    op.execute(
        "CREATE TRIGGER trg_ai_usage_daily_set_updated_at BEFORE UPDATE ON public.ai_usage_daily "
        "FOR EACH ROW EXECUTE FUNCTION public.set_updated_at()"
    )
    # Supabase Data API protection (no policies), like every table in public.
    op.execute("ALTER TABLE public.ai_usage_daily ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_ai_usage_daily_user_id'), table_name='ai_usage_daily')
    op.drop_table('ai_usage_daily')
