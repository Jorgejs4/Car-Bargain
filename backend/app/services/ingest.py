"""Ingesta de `NormalizedListing` en la base de datos (Fase 2).

- Upsert de listings por identidad `(source, source_listing_id)`.
- Vehicle matching normalizado (Fase 5): `match_vehicle` asigna/crea el vehículo
  y conserva la traza en `vehicle_matches`.
- Snapshots append-only (nunca se sobrescriben). Solo se añade uno cuando cambia algo:
  ver otra vez el mismo anuncio actualiza `last_seen_at` y nada más.
- Cada snapshot guarda solo lo que no está en otro sitio (`stored_data`): el plan gratuito de
  Neon da 1 GB. Las direcciones de las fotos, solo cuando cambian (`latest_photos`).
- Señales del texto (lexicón DE/ES) en `listings.text_signals`, con `confidence`+`source`.
- Emite eventos `LISTED`, `PRICE_CHANGED`, `MILEAGE_CHANGED`, `DESCRIPTION_CHANGED`, `REAPPEARED`, `STATUS_CHANGED`.

Se trabaja por bloques: una lectura previa de lo que ya existe y escrituras agrupadas.
El worker (Londres) y la base de datos (Ohio) están lejos, así que cada consulta suelta
cuesta unos 90 ms. Si un bloque falla se divide hasta aislar el anuncio culpable.

El commit lo decide el llamador (task Celery / script); aquí solo se flushea.
"""

import hashlib
import logging
from dataclasses import dataclass, field, fields
from datetime import datetime
from decimal import Decimal

from scrapers.base.condition import extract_condition_signals, languages_for_country
from scrapers.base.detail import seller_text
from scrapers.base.models import NormalizedListing
from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import Session, defer

from app.models import (
    Listing,
    ListingEvent,
    ListingEventType,
    ListingSnapshot,
    ListingStatus,
    VehicleMatch,
)
from app.services.cash_price import (
    financed_price,
    listed_price,
    newly_found_surcharge,
    with_cash_price,
)
from app.services.vehicle_matching import MatchResult, VehicleCandidates, match_vehicle

logger = logging.getLogger(__name__)

_BATCH_SIZE = 100

# Datos que solo trae la ficha en alguno de los portales.
_READ_IN_DETAIL = ("co2_g_km", "weight_kg", "transmission")
# Lo único que se compara con el anuncio anterior: el resto ni se pide a la base de datos.
_COMPARED = (*_READ_IN_DETAIL, "fuel", "year", "specs", "financed_price")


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


@dataclass
class _Seen:
    """Lo último que se guardó de un anuncio, sin lo que pesa: el plan gratuito de Neon
    limita el tráfico y las direcciones de las fotos eran más de la mitad."""

    scraped_at: datetime
    price: Decimal | None
    mileage: int | None
    title: str | None
    description: str | None
    seller_comment: str | None
    raw_data: dict | None  # solo `_COMPARED`
    images: str  # huella de las direcciones de las fotos


# Lo que `listings` o las columnas del snapshot ya tienen.
_IN_COLUMNS = {
    *("source", "source_listing_id", "url", "country", "is_historical", "published_at"),
    *("scraped_at", "price", "currency", "mileage", "title", "description", "seller_comment"),
    *("seller_type", "city"),
}
_STORED = NormalizedListing.model_fields.keys() - _IN_COLUMNS - {"image_urls"}


def stored_data(raw: dict) -> dict:
    """Lo que se guarda en `raw_data`: ni lo que ya está en columnas, ni vacíos, ni las fotos."""
    return {name: value for name, value in raw.items() if name in _STORED and value not in (None, {})}


def latest_photos(listing_id):
    """Direcciones de las fotos de un anuncio (subconsulta): están en el último snapshot que las trae."""
    urls = ListingSnapshot.raw_data["image_urls"]
    return (
        select(urls)
        .where(ListingSnapshot.listing_id == listing_id, func.jsonb_typeof(urls) == "array")
        .order_by(ListingSnapshot.scraped_at.desc(), ListingSnapshot.id.desc())
        .limit(1)
        .scalar_subquery()
    )


def _images_key(urls: list[str]) -> str:
    return hashlib.md5("\n".join(sorted(set(urls))).encode(), usedforsecurity=False).hexdigest()


# La misma huella, calculada en la base de datos ("C" ordena como Python).
_IMAGES_KEY_SQL = """md5(coalesce((
    select string_agg(distinct photo collate "C", E'\\n' order by photo collate "C")
    from jsonb_array_elements_text((
        select raw_data->'image_urls' from listing_snapshots
        where listing_id = listings.id and jsonb_typeof(raw_data->'image_urls') = 'array'
        order by scraped_at desc, id desc limit 1
    )) photos(photo)
), ''))"""


@dataclass
class _Known:
    """Lo que ya hay en la base de datos sobre los anuncios de un bloque."""

    listings: dict[tuple[str, str], Listing]
    snapshots: dict[int, _Seen]  # el último de cada listing
    matches: dict[int, VehicleMatch]


def _load_known(session: Session, batch: list[NormalizedListing]) -> _Known:
    ids_by_source: dict[str, set[str]] = {}
    for nl in batch:
        ids_by_source.setdefault(nl.source, set()).add(nl.source_listing_id)
    listings: dict[tuple[str, str], Listing] = {}
    images: dict[int, str] = {}
    for source, source_ids in ids_by_source.items():
        for listing, key in session.execute(
            select(Listing, literal_column(_IMAGES_KEY_SQL))
            .where(Listing.source == source, Listing.source_listing_id.in_(source_ids))
            .options(defer(Listing.market_analysis))
        ):
            listings[(listing.source, listing.source_listing_id)] = listing
            images[listing.id] = key
    if not listings:
        return _Known(listings, {}, {})

    listing_ids = [listing.id for listing in listings.values()]
    snapshots = session.execute(
        select(
            ListingSnapshot.listing_id,
            ListingSnapshot.scraped_at,
            ListingSnapshot.price,
            ListingSnapshot.mileage,
            ListingSnapshot.title,
            ListingSnapshot.description,
            ListingSnapshot.seller_comment,
            func.jsonb_build_object(
                *(part for name in _COMPARED for part in (name, ListingSnapshot.raw_data[name]))
            ).label("raw_data"),
        )
        .where(ListingSnapshot.listing_id.in_(listing_ids))
        .distinct(ListingSnapshot.listing_id)
        .order_by(
            ListingSnapshot.listing_id, ListingSnapshot.scraped_at.desc(), ListingSnapshot.id.desc()
        )
    )
    matches = session.scalars(select(VehicleMatch).where(VehicleMatch.listing_id.in_(listing_ids)))
    return _Known(
        listings,
        {row.listing_id: _Seen(*row[1:], images[row.listing_id]) for row in snapshots},
        {match.listing_id: match for match in matches},
    )


def _upsert_listing(
    session: Session, nl: NormalizedListing, known: _Known
) -> tuple[Listing, bool, ListingStatus | None]:
    """Crea o actualiza un listing. Devuelve `(listing, created, prev_status)`.

    `prev_status` es el estado previo si el listing ya existía (`None` si es
    nuevo). Reaparecer desde `STALE` o `REMOVED` reactiva a `ACTIVE`; desde
    `SOLD` no (la venta es terminal y requiere intervención manual).
    """
    key = (nl.source, nl.source_listing_id)
    listing = known.listings.get(key)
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
            initial_price=_price(nl),
            published_at=nl.published_at,
            # Los anuncios históricos (Wayback) no son ofertas vivas: nacen REMOVED.
            status=ListingStatus.REMOVED if nl.is_historical else ListingStatus.ACTIVE,
        )
        session.add(listing)
        known.listings[key] = listing
        return listing, True, None

    prev_status = listing.status
    listing.url = nl.url
    listing.seller_type = nl.seller_type
    listing.country = nl.country
    listing.last_seen_at = nl.scraped_at
    if listing.published_at is None:
        listing.published_at = nl.published_at
    if nl.is_historical:
        # Un anuncio que reaparece en un snapshot histórico sigue siendo histórico:
        # nunca vuelve a ACTIVE.
        listing.is_historical = True
    if prev_status in (ListingStatus.REMOVED, ListingStatus.STALE) and not nl.is_historical:
        listing.status = ListingStatus.ACTIVE
    return listing, False, prev_status


def _price(nl: NormalizedListing) -> Decimal:
    """Precio tal como lo guarda la columna `Numeric(12, 2)`."""
    return Decimal(str(nl.price)).quantize(Decimal("0.01"))


def _append_snapshot(
    session: Session, listing: Listing, nl: NormalizedListing, known: _Known
) -> None:
    latest = known.snapshots.get(listing.id)
    photos = _images_key(nl.image_urls)
    raw_data = stored_data(nl.model_dump(mode="json"))
    if latest is None or latest.images != photos:
        raw_data["image_urls"] = nl.image_urls
    snapshot = ListingSnapshot(
        listing_id=listing.id,
        scraped_at=nl.scraped_at,
        price=_price(nl),
        currency=nl.currency,
        mileage=nl.mileage,
        title=nl.title,
        description=nl.description,
        seller_comment=nl.seller_comment,
        seller_type=nl.seller_type,
        location=nl.city,
        raw_data=raw_data,
    )
    session.add(snapshot)
    if latest is None or snapshot.scraped_at >= latest.scraped_at:
        known.snapshots[listing.id] = _Seen(
            snapshot.scraped_at,
            snapshot.price,
            nl.mileage,
            nl.title,
            nl.description,
            nl.seller_comment,
            raw_data,
            photos,
        )


def _keep_seller_text(nl: NormalizedListing, prev: _Seen | None) -> NormalizedListing:
    """Conserva lo ya leído en la ficha (comentario y datos técnicos) cuando el listado no lo trae.

    Las páginas de resultados no incluyen la descripción: su ausencia ahí no
    significa que el vendedor la haya borrado.
    """
    updates = {
        "description": seller_text(nl.description) or (seller_text(prev.description) if prev else None),
        "seller_comment": seller_text(nl.seller_comment)
        or (seller_text(prev.seller_comment) if prev else None),
    }
    known = (prev.raw_data or {}) if prev else {}
    for name in _READ_IN_DETAIL:
        if getattr(nl, name) is None and known.get(name) is not None:
            updates[name] = known[name]
    # Manda lo ya sabido: si la ficha y la búsqueda difieren, no cambia en cada turno.
    updates["specs"] = {**nl.specs, **(known.get("specs") or {})}
    return nl.model_copy(update=updates)


def _snapshot_needed(prev: _Seen | None, nl: NormalizedListing) -> bool:
    if prev is None or nl.is_historical:
        return True
    known = prev.raw_data or {}
    return (
        prev.price != _price(nl)
        or prev.mileage != nl.mileage
        or prev.title != nl.title
        or prev.description != nl.description
        or prev.seller_comment != nl.seller_comment
        or _image_urls_changed(prev, nl)
        or financed_price(prev.raw_data) != nl.financed_price
        # Datos que antes no se reconocían bien y el modelo de precios necesita.
        or bool(nl.fuel and nl.fuel != known.get("fuel"))
        or bool(nl.year and nl.year != known.get("year"))
        or nl.specs != (known.get("specs") or {})
    )


def _detail_outdated(
    listing: Listing,
    prev: _Seen,
    nl: NormalizedListing,
    prev_status: ListingStatus | None,
) -> bool:
    """¿Hay que volver a leer la ficha? El precio al contado solo se sabe por ella."""
    signals = listing.text_signals or {}
    if not signals.get("detail_fetched"):
        return False
    if prev_status != ListingStatus.ACTIVE and str(
        signals.get("detail_fetch_status")
    ).startswith("http_"):
        return True  # se dio por retirado y ha vuelto
    known = financed_price(prev.raw_data)
    return known is not None and known != listed_price(nl.price, {"financed_price": nl.financed_price})


def _image_urls_changed(prev: _Seen | None, nl: NormalizedListing) -> bool:
    """True si la lista de imágenes del snapshot previo difiere de la actual."""
    return prev is not None and prev.images != _images_key(nl.image_urls)


def _emit_events(
    session: Session,
    listing: Listing,
    nl: NormalizedListing,
    prev_snapshot: _Seen | None,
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
        prev_price = prev_snapshot.price
        if prev_price is not None:
            prev_price += newly_found_surcharge(prev_snapshot.raw_data, nl.price, nl.financed_price)
        if prev_price != _price(nl):
            events.append(
                (
                    ListingEventType.PRICE_CHANGED,
                    {"price": str(prev_price)},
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


def _record_match(
    session: Session, listing: Listing, result: MatchResult, nl: NormalizedListing, known: _Known
) -> None:
    """Upsert de la traza de matching en `vehicle_matches` (una fila por listing)."""
    match = known.matches.get(listing.id)
    if match is None:
        match = known.matches[listing.id] = VehicleMatch(listing_id=listing.id)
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


def _match(session: Session, nl: NormalizedListing, candidates: VehicleCandidates) -> MatchResult:
    result = match_vehicle(session, nl, candidates)
    # Completa vehículos creados antes de que el scraper empezase a extraer
    # la versión desde el título (sin cambiar su identidad ni el histórico).
    if not result.vehicle.variant and nl.variant:
        result.vehicle.variant = nl.variant
    if not result.vehicle.generation and nl.generation:
        result.vehicle.generation = nl.generation
    return result


def _ingest_batch(
    session: Session, batch: list[NormalizedListing], candidates: VehicleCandidates
) -> IngestResult:
    """Ingesta un bloque con un envío por fase: vehículos, listings y su histórico.

    Cada fase necesita los ids que genera la anterior.
    """
    totals = IngestResult()
    known = _load_known(session, batch)
    batch = [with_cash_price(nl) for nl in batch]

    matches = [_match(session, nl, candidates) for nl in batch]
    session.flush()

    upserts = []
    for nl, match in zip(batch, matches, strict=True):
        upsert = _upsert_listing(session, nl, known)
        upsert[0].vehicle_id = match.vehicle.id
        upserts.append(upsert)
    session.flush()

    for nl, match, (listing, created, prev_status) in zip(batch, matches, upserts, strict=True):
        _record_match(session, listing, match, nl, known)
        prev_snapshot = known.snapshots.get(listing.id)
        nl = with_cash_price(_keep_seller_text(nl, prev_snapshot))
        if prev_snapshot is not None:
            if listing.initial_price is not None:
                listing.initial_price += newly_found_surcharge(
                    prev_snapshot.raw_data, nl.price, nl.financed_price
                )
            if _detail_outdated(listing, prev_snapshot, nl, prev_status):
                listing.text_signals = {**listing.text_signals, "detail_outdated": True}
        if _snapshot_needed(prev_snapshot, nl):
            _append_snapshot(session, listing, nl, known)
            totals.snapshots_appended += 1
            # El análisis de la ficha (texto completo y estado declarado) es mejor
            # que el del listado: no se degrada en cada pasada del scraper.
            if not (listing.text_signals or {}).get("detail_fetched"):
                listing.text_signals = _condition_signals_for(nl)
        events = _emit_events(
            session, listing, nl, prev_snapshot, created=created, prev_status=prev_status
        )
        totals.events_emitted += events
        if created:
            totals.listings_created += 1
        else:
            totals.listings_updated += 1
        totals.affected_listing_ids.append(listing.id)
        if not nl.is_historical and (
            created
            or prev_status in (ListingStatus.REMOVED, ListingStatus.STALE)
            or events > 0
            or _image_urls_changed(prev_snapshot, nl)
        ):
            totals.changed_listing_ids.append(listing.id)
    session.flush()
    return totals


def ingest_listings(session: Session, listings: list[NormalizedListing]) -> IngestResult:
    result = IngestResult()
    candidates = VehicleCandidates(session)
    pending = [listings[i : i + _BATCH_SIZE] for i in range(0, len(listings), _BATCH_SIZE)]
    pending.reverse()
    while pending:
        batch = pending.pop()
        try:
            # Sin autoflush: cada consulta intermedia partiría las escrituras agrupadas.
            with session.no_autoflush, session.begin_nested():
                done = _ingest_batch(session, batch, candidates)
        except Exception:
            # El savepoint puede haber deshecho vehículos recién creados.
            candidates = VehicleCandidates(session)
            if len(batch) > 1:
                middle = len(batch) // 2
                pending += [batch[middle:], batch[:middle]]
                continue
            nl = batch[0]
            logger.exception("Fallo al ingestar anuncio %s/%s", nl.source, nl.source_listing_id)
            result.skipped += 1
            continue
        for item in fields(IngestResult):
            setattr(result, item.name, getattr(result, item.name) + getattr(done, item.name))
    return result
