"""Mantiene la base dentro del plan gratuito de Neon.

Al llegar a 1 GB Neon rechaza las escrituras. Antes de eso se borran los anuncios que menos
aportan, los que hace más que no se ven: primero los que ya no están activos.
"""

import logging
import math

from sqlalchemy import delete, exists, func, select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import (
    FavoriteListing,
    Listing,
    ListingEvent,
    ListingSnapshot,
    ListingStatus,
    PhotoAnalysis,
    VehicleMatch,
)

logger = logging.getLogger(__name__)

_MB = 1024 * 1024
# Bytes de cabecera y puntero que PostgreSQL añade a cada fila.
_ROW_OVERHEAD = 28
_TABLES = [m.__table__ for m in (Listing, ListingSnapshot, ListingEvent, PhotoAnalysis, VehicleMatch)]


def free_space(session: Session, max_mb: int = settings.database_max_mb) -> dict[str, int]:
    """Borra los anuncios que sobran para que lo ocupado no pase de `max_mb`.

    Nunca borra los favoritos, los vendidos ni los históricos: no se pueden recuperar.
    """
    limit = max_mb * _MB
    used = disk = _disk_bytes(session)
    if used > limit:
        _vacuum(session)
        used = _data_bytes(session)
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
        _vacuum(session)
    active = deleted.count(ListingStatus.ACTIVE)
    if active:
        logger.warning("Base llena: %s anuncios activos borrados por falta de sitio", active)
    return {
        "disk_mb": disk // _MB,
        "used_mb": used // _MB,
        "deleted": len(deleted),
        "deleted_active": active,
    }


def _disk_bytes(session: Session) -> int:
    return session.scalar(select(func.pg_database_size(func.current_database())))


def _data_bytes(session: Session) -> int:
    """Lo que pesan las filas y los índices, sin los huecos.

    PostgreSQL no devuelve el sitio de lo borrado, lo reutiliza: el disco no baja aunque
    haya sitio de sobra, y decidir por él borraría anuncios sin parar.
    """
    total = 0
    for table in _TABLES:
        row = sum(func.coalesce(func.pg_column_size(column), 0) for column in table.columns)
        total += session.scalar(select(func.coalesce(func.sum(row + _ROW_OVERHEAD), 0)))
        total += session.scalar(select(func.pg_indexes_size(table.name)))
    return int(total)


def _vacuum(session: Session) -> None:
    """Deja reutilizable el sitio de las filas borradas o reescritas.

    PostgreSQL lo hace solo, pero no mientras Neon está apagado entre turnos.
    """
    session.commit()
    with session.get_bind().connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text(f"VACUUM (PARALLEL 0) {', '.join(table.name for table in _TABLES)}"))
