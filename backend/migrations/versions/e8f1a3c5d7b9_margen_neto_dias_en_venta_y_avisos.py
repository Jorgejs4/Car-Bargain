"""margen neto, precio inicial, fecha de publicacion y avisos de busquedas y favoritos"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e8f1a3c5d7b9"
down_revision: str | Sequence[str] | None = "c7d2e4f6a8b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("listings", sa.Column("net_margin", sa.Float(), nullable=True))
    op.create_index("ix_listings_net_margin", "listings", ["net_margin"])
    op.add_column("listings", sa.Column("initial_price", sa.Numeric(12, 2), nullable=True))
    op.add_column("listings", sa.Column("published_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(
        """
        UPDATE listings SET initial_price = first.price
        FROM (
            SELECT DISTINCT ON (listing_id) listing_id, price
            FROM listing_snapshots WHERE price IS NOT NULL
            ORDER BY listing_id, scraped_at, id
        ) AS first
        WHERE first.listing_id = listings.id
        """
    )

    op.add_column(
        "saved_searches", sa.Column("notify", sa.Boolean(), nullable=False, server_default=sa.true())
    )
    # Las búsquedas que ya existen avisan de lo que salga desde ahora, no de lo anterior.
    op.add_column(
        "saved_searches",
        sa.Column("notify_since", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.add_column(
        "notifications", sa.Column("event", sa.String(40), nullable=False, server_default="new")
    )
    op.drop_constraint("uq_notifications_preference_listing", "notifications", type_="unique")
    op.create_unique_constraint(
        "uq_notifications_preference_listing_event",
        "notifications",
        ["preference_id", "listing_id", "event"],
    )


def downgrade() -> None:
    op.execute("DELETE FROM notifications WHERE event <> 'new'")
    op.drop_constraint("uq_notifications_preference_listing_event", "notifications", type_="unique")
    op.create_unique_constraint(
        "uq_notifications_preference_listing", "notifications", ["preference_id", "listing_id"]
    )
    op.drop_column("notifications", "event")
    op.drop_column("saved_searches", "notify_since")
    op.drop_column("saved_searches", "notify")
    op.drop_column("listings", "published_at")
    op.drop_column("listings", "initial_price")
    op.drop_index("ix_listings_net_margin", table_name="listings")
    op.drop_column("listings", "net_margin")
