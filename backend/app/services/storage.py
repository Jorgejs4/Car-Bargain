"""Mantiene la base dentro del plan gratuito de Neon.

Al llegar a 1 GB Neon rechaza las escrituras. Antes de eso se borran los anuncios que menos
aportan, los que hace más que no se ven: primero los que ya no están activos.
"""

import logging
import math

from sqlalchemy import delete, exists, func, select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import FavoriteListing, Listing, ListingStatus

logger = logging.getLogger(__name__)

# PostgreSQL no devuelve el sitio de lo borrado, lo reutiliza: el tamaño de la base no baja
# aunque haya sitio de sobra, así que hay que descontarlo. Solo cuentan los huecos en los que
# cabe una fila de las grandes (unos 2 KB); los menores se quedan vacíos.
_USED_BYTES = text(
    """
    SELECT pg_database_size(current_database()) - coalesce(sum(page.avail), 0)
    FROM pg_class
    CROSS JOIN LATERAL pg_freespace(pg_class.oid) AS page
    WHERE relkind IN ('r', 't', 'i')
      AND page.avail > 2100
      AND relnamespace IN ('public'::regnamespace, 'pg_toast'::regnamespace)
    """
)
_TABLES = "listings, listing_snapshots, listing_events, photo_analyses, vehicle_matches"


def free_space(session: Session, max_mb: int = settings.database_max_mb) -> dict[str, int]:
    """Borra los anuncios que sobran para que lo ocupado no pase de `max_mb`.

    Nunca borra los favoritos, los vendidos ni los históricos: no se pueden recuperar.
    """
    limit = max_mb * 1024 * 1024
    used = _used_bytes(session)
    if used > limit:
        # Lo que dejan las actualizaciones no cuenta como libre hasta limpiarlo.
        _vacuum(session)
        used = _used_bytes(session)
    deleted = []
    if used > limit:
        listings = session.scalar(select(func.count()).select_from(Listing))
        surplus = (
            select(Listing.id)
            .where(
                Listing.status != ListingStatus.SOLD,
                Listing.is_historical.is_(False),
                ~exists().where(FavoriteListing.listing_id == Listing.id),
            )
            .order_by(Listing.status == ListingStatus.ACTIVE, Listing.last_seen_at.nullsfirst())
            .limit(math.ceil((used - limit) * listings / used))
        )
        deleted = session.scalars(
            delete(Listing)
            .where(Listing.id.in_(surplus))
            .returning(Listing.status)
            .execution_options(synchronize_session=False)
        ).all()
        session.commit()
        _vacuum(session)
    active = deleted.count(ListingStatus.ACTIVE)
    if active:
        logger.warning("Base llena: %s anuncios activos borrados por falta de sitio", active)
    return {"used_mb": used // (1024 * 1024), "deleted": len(deleted), "deleted_active": active}


def _used_bytes(session: Session) -> int:
    used = int(session.scalar(_USED_BYTES))
    session.commit()
    return used


def _vacuum(session: Session) -> None:
    """Deja reutilizable el sitio de las filas borradas o reescritas."""
    with session.get_bind().connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text(f"VACUUM {_TABLES}"))
