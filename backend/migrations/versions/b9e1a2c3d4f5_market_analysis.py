"""Análisis de mercado por país en listings."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "b9e1a2c3d4f5"
down_revision = "a8d0f1e2b3c4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("listings", sa.Column("market_analysis", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("listings", "market_analysis")
