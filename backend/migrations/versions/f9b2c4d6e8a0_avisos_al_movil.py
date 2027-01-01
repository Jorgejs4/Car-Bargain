"""avisos al móvil (Web Push)"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f9b2c4d6e8a0"
down_revision: str | Sequence[str] | None = "e8f1a3c5d7b9"
branch_labels = None
depends_on = None


def _created_at() -> sa.Column:
    return sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.create_table(
        "push_keys",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("private_key", sa.String(64), nullable=False),
        _created_at(),
    )
    op.create_table(
        "push_subscriptions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_key", sa.String(64), nullable=False),
        sa.Column("endpoint", sa.Text(), nullable=False, unique=True),
        sa.Column("p256dh", sa.String(128), nullable=False),
        sa.Column("auth", sa.String(64), nullable=False),
        _created_at(),
    )
    op.create_index("ix_push_subscriptions_user_key", "push_subscriptions", ["user_key"])


def downgrade() -> None:
    op.drop_table("push_subscriptions")
    op.drop_table("push_keys")
