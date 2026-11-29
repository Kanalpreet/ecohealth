"""env_cache: allow the Travel Mode providers 'climate' and 'hospitals'

Written by hand (Alembic does not detect CHECK constraint changes). The Trip Health
Plan caches the seasonal estimate (Open-Meteo archive) and hospitals (OpenStreetMap
Overpass) per grid cell for 30 days. See docs/travel.md and docs/caching.md.

Revision ID: 3c1e7a9b5d20
Revises: 806a4a81b524
Create Date: 2026-11-29 10:00:00

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = '3c1e7a9b5d20'
down_revision: Union[str, Sequence[str], None] = '806a4a81b524'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CONSTRAINT = "ck_env_cache_provider_valid"
OLD = "provider IN ('weather', 'air_quality', 'elevation', 'openaq')"
NEW = "provider IN ('weather', 'air_quality', 'elevation', 'openaq', 'climate', 'hospitals')"


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_constraint(op.f(CONSTRAINT), "env_cache", type_="check")
    op.create_check_constraint(op.f(CONSTRAINT), "env_cache", NEW)


def downgrade() -> None:
    """Downgrade schema. Deletes cached travel rows (public data, re-fetched on demand)."""
    op.execute("DELETE FROM public.env_cache WHERE provider IN ('climate', 'hospitals')")
    op.drop_constraint(op.f(CONSTRAINT), "env_cache", type_="check")
    op.create_check_constraint(op.f(CONSTRAINT), "env_cache", OLD)
