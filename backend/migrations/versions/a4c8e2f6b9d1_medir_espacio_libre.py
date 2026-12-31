"""pg_freespacemap: medir el sitio que la base puede reutilizar"""

from collections.abc import Sequence

from alembic import op

revision: str = "a4c8e2f6b9d1"
down_revision: str | Sequence[str] | None = "e8f1a3c5d7b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_freespacemap")


def downgrade() -> None:
    op.execute("DROP EXTENSION IF EXISTS pg_freespacemap")
