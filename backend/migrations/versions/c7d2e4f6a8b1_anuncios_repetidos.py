"""anuncios repetidos del mismo coche"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c7d2e4f6a8b1"
down_revision: Union[str, Sequence[str], None] = "b9e1a2c3d4f5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("listings", sa.Column("duplicate_of_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "listings_duplicate_of_id_fkey",
        "listings",
        "listings",
        ["duplicate_of_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_listings_duplicate_of_id", "listings", ["duplicate_of_id"])


def downgrade() -> None:
    op.drop_index("ix_listings_duplicate_of_id", table_name="listings")
    op.drop_constraint("listings_duplicate_of_id_fkey", "listings", type_="foreignkey")
    op.drop_column("listings", "duplicate_of_id")
