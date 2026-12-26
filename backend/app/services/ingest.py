"""Ingesta de `NormalizedListing` en la base de datos (Fase 2).

- Upsert de listings por identidad `(source, source_listing_id)`.
- Vehicle matching normalizado (Fase 5): `match_vehicle` asigna/crea el vehículo
  y conserva la traza en `vehicle_matches`.
- Snapshots append-only (nunca se sobrescriben). Solo se añade uno cuando cambia algo:
  ver otra vez el mismo anuncio actualiza `last_seen_at` y nada más.
- `condition_signals` de texto (lexicón DE/ES) en cada snapshot, con `confidence`+`source`.
- Emite eventos `LISTED`, `PRICE_CHANGED`, `MILEAGE_CHANGED`, `DESCRIPTION_CHANGED`, `REAPPEARED`, `STATUS_CHANGED`.

El commit lo decide el llamador (task Celery / script); aquí solo se flushea.
"""

import logging
from dataclasses import dataclass, field
from decimal import Decimal

from scrapers.base.condition import extract_condition_signals, languages_for_country
from scrapers.base.detail import seller_text
from scrapers.base.models import NormalizedListing
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Listing,
    ListingEvent,
    ListingEventType,
    ListingSnapshot,
    ListingStatus,
    VehicleMatch,
)
from app.services.vehicle_matching import VehicleCandidates, match_vehicle

logger = logging.getLogger(__name__)

def _condition_signals_for(nl: NormalizedListing) -> dict:
    text = " ".join(part for part in (nl.title, nl.description, nl.seller_comment) if part)
    return extract_condition_signals(
        text,
        lang=languages_for_country(nl.country),
        source="listing_text",
        title=nl.title,
        description=nl.description,
    )


@dataclass
class IngestResult:
    listings_created: int = 0
    listings_updated: int = 0
    snapshots_appended: int = 0
    events_emitted: int = 0
    skipped: int = 0
    # Ids de los listings creados o actualizados en esta ejecución (para tareas posteriores).
    affected_listing_ids: list[int] = field(default_factory=list)
    # Ids de listings nuevos o con cambios reales (precio/km/título/imágenes/estado).
    # Los ya vistos e idénticos no entran aquí: se saltan descarga de imágenes y CV.
    changed_listing_ids: list[int] = field(default_factory=list)


def upsert_listing(session: Session, nl: NormalizedListing) -> tuple[Listing, bool, ListingStatus | None]:
    """Crea o actualiza un listing. Devuelve `(listing, created, prev_status)`.

    `prev_status` es el estado previo si el listing ya existía (`None` si es
    nuevo). Reaparecer desde `STALE` o `REMOVED` reactiva a `ACTIVE`; desde
    `SOLD` no (la venta es terminal y requiere intervención manual).
    """
    listing = session.scalar(
        select(Listing).where(
            Listing.source == nl.source,
            Listing.source_listing_id == nl.source_listing_id,
        )
    )
    if listing is None:
        listing = Listing(
            source=nl.source,
            source_listing_id=nl.source_listing_id,
            url=nl.url,
            seller_type=nl.seller_type,
            country=nl.country,
            first_seen_at=nl.scraped_at,
            last_seen_at=nl.scraped_at,
            is_historical=nl.is_historical,
            # Los anuncios históricos (Wayback) no son ofertas vivas: nacen REMOVED.
            status=ListingStatus.REMOVED if nl.is_historical else ListingStatus.ACTIVE,
        )
        session.add(listing)
        session.flush()
        return listing, True, None

    prev_status = listing.status
    listing.url = nl.url
    listing.seller_type = nl.seller_type
    listing.country = nl.country
    listing.last_seen_at = nl.scraped_at
    if nl.is_historical:
        # Un anuncio que reaparece en un snapshot histórico sigue siendo histórico:
        # nunca vuelve a ACTIVE.
        listing.is_historical = True
    if prev_status in (ListingStatus.REMOVED, ListingStatus.STALE) and not nl.is_historical:
        listing.status = ListingStatus.ACTIVE
    return listing, False, prev_status


def _latest_snapshot(session: Session, listing_id: int) -> ListingSnapshot | None:
    return session.scalar(
        select(ListingSnapshot)
        .where(ListingSnapshot.listing_id == listing_id)
        .order_by(ListingSnapshot.scraped_at.desc())
        .limit(1)
    )


def _append_snapshot(session: Session, listing: Listing, nl: NormalizedListing) -> dict:
    condition_signals = _condition_signals_for(nl)
    session.add(
        ListingSnapshot(
            listing_id=listing.id,
            scraped_at=nl.scraped_at,
            price=nl.price,
            currency=nl.currency,
            mileage=nl.mileage,
            title=nl.title,
            description=nl.description,
            seller_comment=nl.seller_comment,
            seller_type=nl.seller_type,
            location=nl.city,
            condition_signals=condition_signals,
            raw_data=nl.model_dump(mode="json"),
        )
    )
    return condition_signals


def _keep_seller_text(nl: NormalizedListing, prev: ListingSnapshot | None) -> NormalizedListing:
    """Conserva el comentario ya leído en la ficha cuando el listado no lo trae.

    Las páginas de resultados no incluyen la descripción: su ausencia ahí no
    significa que el vendedor la haya borrado.
    """
    updates = {
        "description": seller_text(nl.description) or (seller_text(prev.description) if prev else None),
        "seller_comment": seller_text(nl.seller_comment)
        or (seller_text(prev.seller_comment) if prev else None),
    }
    return nl.model_copy(update=updates)


def _snapshot_needed(prev: ListingSnapshot | None, nl: NormalizedListing) -> bool:
    if prev is None or nl.is_historical:
        return True
    return (
        prev.price != Decimal(str(nl.price)).quantize(Decimal("0.01"))
        or prev.mileage != nl.mileage
        or prev.title != nl.title
        or prev.description != nl.description
        or prev.seller_comment != nl.seller_comment
        or _image_urls_changed(prev, nl)
        # Dato que antes no se reconocía y el modelo de precios necesita.
        or bool(nl.fuel and not (prev.raw_data or {}).get("fuel"))
    )


def _image_urls_changed(prev_snapshot: ListingSnapshot | None, nl: NormalizedListing) -> bool:
    """True si la lista de imágenes del snapshot previo difiere de la actual."""
    if prev_snapshot is None:
        return False
    prev_urls = set((prev_snapshot.raw_data or {}).get("image_urls") or [])
    return set(nl.image_urls) != prev_urls


def _emit_events(
    session: Session,
    listing: Listing,
    nl: NormalizedListing,
    prev_snapshot: ListingSnapshot | None,
    *,
    created: bool,
    prev_status: ListingStatus | None,
) -> int:
    events: list[tuple[ListingEventType, dict | None, dict | None]] = []
    if prev_status == ListingStatus.REMOVED and not nl.is_historical:
        events.append((ListingEventType.REAPPEARED, None, {"status": ListingStatus.ACTIVE.value}))
    elif prev_status == ListingStatus.STALE and not nl.is_historical:
        events.append(
            (
                ListingEventType.STATUS_CHANGED,
                {"status": ListingStatus.STALE.value},
                {"status": ListingStatus.ACTIVE.value},
            )
        )
    elif created and not nl.is_historical:
        events.append((ListingEventType.LISTED, None, {"price": str(nl.price)}))
    elif prev_snapshot is not None:
        if prev_snapshot.price != nl.price:
            events.append(
                (
                    ListingEventType.PRICE_CHANGED,
                    {"price": str(prev_snapshot.price)},
                    {"price": str(nl.price)},
                )
            )
        if prev_snapshot.mileage != nl.mileage and nl.mileage is not None and prev_snapshot.mileage is not None:
            events.append(
                (
                    ListingEventType.MILEAGE_CHANGED,
                    {"mileage": prev_snapshot.mileage},
                    {"mileage": nl.mileage},
                )
            )
        if (prev_snapshot.title, prev_snapshot.description) != (nl.title, nl.description):
            events.append(
                (
                    ListingEventType.DESCRIPTION_CHANGED,
                    {"title": prev_snapshot.title, "description": prev_snapshot.description},
                    {"title": nl.title, "description": nl.description},
                )
            )
    for event_type, old_value, new_value in events:
        session.add(
            ListingEvent(
                listing_id=listing.id,
                event_type=event_type,
                event_timestamp=nl.scraped_at,
                old_value=old_value,
                new_value=new_value,
            )
        )
    return len(events)


def _record_match(session: Session, listing: Listing, result, nl: NormalizedListing) -> None:
    """Upsert de la traza de matching en `vehicle_matches` (una fila por listing)."""
    match = session.scalar(select(VehicleMatch).where(VehicleMatch.listing_id == listing.id))
    if match is None:
        match = VehicleMatch(listing_id=listing.id)
        session.add(match)
    match.vehicle_id = result.vehicle.id
    match.strategy = result.strategy
    match.confidence = result.confidence
    match.normalized_value = result.normalized_value
    match.raw_value = {
        "brand": nl.brand,
        "model": nl.model,
        "generation": nl.generation,
        "variant": nl.variant,
        "fuel": nl.fuel,
        "transmission": nl.transmission,
    }
    match.source = "vehicle_matching"
    session.flush()


def _ingest_one(
    session: Session, nl: NormalizedListing, candidates: VehicleCandidates
) -> tuple[Listing, bool, int, bool, bool]:
    """Ingesta un anuncio. Devuelve `(listing, created, events, changed, snapshot_added)`."""
    listing, created, prev_status = upsert_listing(session, nl)
    result = match_vehicle(session, nl, candidates)
    listing.vehicle_id = result.vehicle.id
    # Completa vehículos creados antes de que el scraper empezase a extraer
    # la versión desde el título (sin cambiar su identidad ni el histórico).
    if not result.vehicle.variant and nl.variant:
        result.vehicle.variant = nl.variant
    if not result.vehicle.generation and nl.generation:
        result.vehicle.generation = nl.generation
    _record_match(session, listing, result, nl)
    prev_snapshot = _latest_snapshot(session, listing.id)
    nl = _keep_seller_text(nl, prev_snapshot)
    snapshot_added = _snapshot_needed(prev_snapshot, nl)
    if snapshot_added:
        condition_signals = _append_snapshot(session, listing, nl)
        # El análisis de la ficha (texto completo y estado declarado) es mejor
        # que el del listado: no se degrada en cada pasada del scraper.
        if not (listing.text_signals or {}).get("detail_fetched"):
            listing.text_signals = condition_signals
    events = _emit_events(
        session, listing, nl, prev_snapshot, created=created, prev_status=prev_status
    )
    changed = not nl.is_historical and (
        created
        or prev_status in (ListingStatus.REMOVED, ListingStatus.STALE)
        or events > 0
        or _image_urls_changed(prev_snapshot, nl)
    )
    return listing, created, events, changed, snapshot_added


def ingest_listings(session: Session, listings: list[NormalizedListing]) -> IngestResult:
    result = IngestResult()
    candidates = VehicleCandidates(session)
    for nl in listings:
        try:
            with session.begin_nested():
                listing, created, events, changed, snapshot_added = _ingest_one(session, nl, candidates)
        except Exception:
            logger.exception("Fallo al ingestar anuncio %s/%s", nl.source, nl.source_listing_id)
            result.skipped += 1
            # El savepoint puede haber deshecho vehículos recién creados.
            candidates = VehicleCandidates(session)
            continue
        if created:
            result.listings_created += 1
        else:
            result.listings_updated += 1
        result.affected_listing_ids.append(listing.id)
        if changed:
            result.changed_listing_ids.append(listing.id)
        result.snapshots_appended += int(snapshot_added)
        result.events_emitted += events
    return result
