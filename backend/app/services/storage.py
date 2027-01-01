"""Mantiene la base dentro del plan gratuito de Neon.

Al llegar a 1 GB Neon rechaza las escrituras. Antes de eso se quita lo repetido que guardaron
versiones anteriores y, si no basta, se borran los anuncios que menos aportan, los que hace más
que no se ven: primero los que ya no están activos.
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
from app.services.ingest import IN_COLUMNS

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
    compacted = 0
    if used > limit:
        compacted = _compact(session)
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
        "compacted": compacted,
        "deleted": len(deleted),
        "deleted_active": active,
    }


# Un snapshot más nuevo del mismo anuncio.
_NEWER = """exists (select 1 from listing_snapshots n where n.listing_id = s.listing_id
    and (n.scraped_at, n.id) > (s.scraped_at, s.id)"""

_COMPACT = (
    # Lo que ya está en columnas.
    """update listing_snapshots set raw_data = raw_data - cast(:columns as text[])
    where jsonb_typeof(raw_data) = 'object' and jsonb_exists_any(raw_data, :columns)""",
    # Fotos que nadie lee: valen las del último snapshot que las trae (`latest_photos`).
    f"""update listing_snapshots s set raw_data = raw_data - 'image_urls'
    where jsonb_exists(raw_data, 'image_urls') and {_NEWER}
    and jsonb_typeof(n.raw_data->'image_urls') = 'array')""",
    # El estado declarado solo se enseña el del último snapshot.
    f"""update listing_snapshots s set condition_signals = null
    where condition_signals is not null and {_NEWER})""",
)


def _compact(session: Session) -> int:
    """Quita de los snapshots lo repetido o que nadie lee. Devuelve las filas reescritas."""
    rewritten = sum(
        session.execute(
            text(statement), {"columns": sorted(IN_COLUMNS)} if ":columns" in statement else {}
        ).rowcount
        for statement in _COMPACT
    )
    session.commit()
    return rewritten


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
