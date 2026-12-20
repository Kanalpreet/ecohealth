"""Phase 4: web push subscriptions; alerts get type 'routine', action_url and ai_written

Written by hand (reviewed against app/models/push.py and app/models/alert.py).
push_subscriptions has Row Level Security like every table in public (no policies: the
Data API sees nothing). Deleting a user deletes their subscriptions (CASCADE).

Revision ID: b8d2f4a6c1e3
Revises: a7c3e9f1b2d4
Create Date: 2026-12-10 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'b8d2f4a6c1e3'
down_revision: Union[str, Sequence[str], None] = 'a7c3e9f1b2d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_TYPES = "type IN ('air', 'weather', 'family', 'travel')"
NEW_TYPES = "type IN ('air', 'weather', 'family', 'travel', 'routine')"


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_constraint(op.f('ck_alerts_type_valid'), 'alerts', type_='check')
    op.create_check_constraint(op.f('ck_alerts_type_valid'), 'alerts', NEW_TYPES)
    op.add_column('alerts', sa.Column('action_url', sa.String(length=200), nullable=True))
    op.add_column('alerts', sa.Column('ai_written', sa.Boolean(), server_default=sa.text('false'), nullable=False))

    op.create_table('push_subscriptions',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('endpoint', sa.String(length=1000), nullable=False),
    sa.Column('p256dh', sa.String(length=200), nullable=False),
    sa.Column('auth', sa.String(length=100), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("endpoint LIKE 'https://%'", name=op.f('ck_push_subscriptions_endpoint_https')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_push_subscriptions_user_id_users'),
                            ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_push_subscriptions')),
    sa.UniqueConstraint('endpoint', name=op.f('uq_push_subscriptions_endpoint'))
    )
    op.create_index(op.f('ix_push_subscriptions_user_id'), 'push_subscriptions', ['user_id'])
    op.execute("ALTER TABLE public.push_subscriptions ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    """Downgrade schema (routine alerts are removed so the old type check holds again)."""
    op.drop_index(op.f('ix_push_subscriptions_user_id'), table_name='push_subscriptions')
    op.drop_table('push_subscriptions')
    op.drop_column('alerts', 'ai_written')
    op.drop_column('alerts', 'action_url')
    op.execute("DELETE FROM public.alerts WHERE type = 'routine'")
    op.drop_constraint(op.f('ck_alerts_type_valid'), 'alerts', type_='check')
    op.create_check_constraint(op.f('ck_alerts_type_valid'), 'alerts', OLD_TYPES)
