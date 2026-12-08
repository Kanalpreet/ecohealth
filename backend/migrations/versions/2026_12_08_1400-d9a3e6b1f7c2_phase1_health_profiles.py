"""phase 1: self member, relation, health notes, condition suggestions, emergency contacts

Written by hand (reviewed against app/models/family_member.py and app/models/user.py).
See docs/api-contract-phase1.md.

Schema:
- family_members: relation (default 'other'), is_self, health_notes (max 300),
  condition_suggestions (jsonb, default []); age becomes nullable (a self member can
  exist before the user gives an age). One self member per user (partial unique index).
- users: emergency_contacts (jsonb, default []).

Data (existing users):
1. If a member has the same name as the account (case-insensitive), the oldest such
   member becomes the self member (no duplicate "me").
2. Every user still without a self member gets one: name = the account name, age NULL.

Downgrade drops the new columns; self members created by step 2 with age NULL are
deleted first so age can be NOT NULL again (members marked in step 1 are kept).

Revision ID: d9a3e6b1f7c2
Revises: c5e8a1f4b203
Create Date: 2026-12-08 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'd9a3e6b1f7c2'
down_revision: Union[str, Sequence[str], None] = 'c5e8a1f4b203'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

RELATIONS = ("self", "father", "mother", "spouse", "son", "daughter", "brother", "sister",
             "grandfather", "grandmother", "other")


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('family_members', sa.Column('relation', sa.String(length=16), server_default=sa.text("'other'"), nullable=False))
    op.add_column('family_members', sa.Column('is_self', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.add_column('family_members', sa.Column('health_notes', sa.String(length=300), nullable=True))
    op.add_column('family_members', sa.Column(
        'condition_suggestions', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False))
    op.alter_column('family_members', 'age', existing_type=sa.Integer(), nullable=True)
    op.add_column('users', sa.Column(
        'emergency_contacts', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False))

    # ---- data: one self member per existing user ----
    op.execute("""
        UPDATE family_members AS fm
        SET is_self = true, relation = 'self'
        FROM (
            SELECT DISTINCT ON (m.user_id) m.id
            FROM family_members m JOIN users u ON u.id = m.user_id
            WHERE lower(btrim(m.name)) = lower(btrim(u.name))
            ORDER BY m.user_id, m.created_at, m.id
        ) AS pick
        WHERE fm.id = pick.id
    """)
    op.execute("""
        INSERT INTO family_members (user_id, name, age, relation, is_self)
        SELECT u.id, u.name, NULL, 'self', true
        FROM users u
        WHERE NOT EXISTS (SELECT 1 FROM family_members m WHERE m.user_id = u.id AND m.is_self)
    """)

    relations = ", ".join(f"'{r}'" for r in RELATIONS)
    op.create_check_constraint(op.f('ck_family_members_relation_valid'), 'family_members', f"relation IN ({relations})")
    op.create_check_constraint(
        op.f('ck_family_members_self_relation_consistent'), 'family_members', "is_self = (relation = 'self')")
    op.create_index('uq_family_members_one_self', 'family_members', ['user_id'], unique=True,
                    postgresql_where=sa.text('is_self'))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('uq_family_members_one_self', table_name='family_members', postgresql_where=sa.text('is_self'))
    op.drop_constraint(op.f('ck_family_members_self_relation_consistent'), 'family_members', type_='check')
    op.drop_constraint(op.f('ck_family_members_relation_valid'), 'family_members', type_='check')
    op.execute("DELETE FROM family_members WHERE is_self AND age IS NULL")
    op.execute("UPDATE family_members SET age = 0 WHERE age IS NULL")  # none expected; keeps NOT NULL valid
    op.alter_column('family_members', 'age', existing_type=sa.Integer(), nullable=False)
    op.drop_column('users', 'emergency_contacts')
    op.drop_column('family_members', 'condition_suggestions')
    op.drop_column('family_members', 'health_notes')
    op.drop_column('family_members', 'is_self')
    op.drop_column('family_members', 'relation')
