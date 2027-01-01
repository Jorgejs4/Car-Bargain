"""Motor de alertas (Fase 10): avisa de anuncios ACTIVE que interesan a una cuenta.

- Preferencias: el anuncio cumple TODOS los filtros configurados (presupuesto,
  rentabilidad, técnicos, región). Sin filtros, solo oportunidades.
- Búsquedas guardadas: coches que aparecen o cambian de precio después de guardarla.
- Favoritos: bajadas de precio.

Búsquedas y favoritos avisan una vez por coche y precio, aunque encaje en varias; las
preferencias, solo de los coches de los que aún no se ha avisado.
"""

import logging
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session, defer

from app.core.config import settings
from app.models import (
    AlertPreference,
    FavoriteListing,
    Listing,
    ListingEvent,
    ListingEventType,
    ListingStatus,
    Notification,
    NotificationStatus,
    PushSubscription,
    SavedSearch,
    Vehicle,
)
from app.services.deal_filters import is_clean_deal
from app.services.listings_query import build_conditions, latest_snapshots, own_field
from app.services.saved_search import search_filters

logger = logging.getLogger(__name__)

_EU_COUNTRIES = {"DE", "FR", "IT", "NL", "BE", "AT", "LU"}


@dataclass
class EvalResult:
    checked: int = 0
    matched: int = 0
    notified: int = 0
    deduped: int = 0

    def __add__(self, other: "EvalResult") -> "EvalResult":
        return EvalResult(
            checked=self.checked + other.checked,
            matched=self.matched + other.matched,
            notified=self.notified + other.notified,
            deduped=self.deduped + other.deduped,
        )


@dataclass(frozen=True)
class LatestPrice:
    """Lo que dice el propio anuncio; el vehículo emparejado puede diferir un poco."""

    price: Decimal | None
    mileage: int | None
    year: int | None = None
    fuel: str | None = None
    transmission: str | None = None


def _matches(pref: AlertPreference, li: Listing, vehicle: Vehicle | None, snap: LatestPrice | None) -> bool:
    """True si el listing cumple todos los filtros configurados (los None se ignoran)."""
    if snap is None or snap.price is None:
        return False
    if not is_clean_deal(li.text_signals, li.photo_signals, li.needs_review):
        return False

    price = float(snap.price)

    if pref.max_purchase_price is not None and price > pref.max_purchase_price:
        return False
    if (
        pref.max_total_cost is not None
        and (li.total_cost_es is None or li.total_cost_es > pref.max_total_cost)
    ):
        return False

    if (
        pref.min_profit is not None
        and (li.net_margin is None or li.net_margin < pref.min_profit)
    ):
        return False
    if pref.min_roi is not None and (li.roi is None or li.roi < pref.min_roi):
        return False
    if (
        pref.min_bargain_score is not None
        and (li.bargain_score is None or li.bargain_score < pref.min_bargain_score)
    ):
        return False
    if (
        pref.max_risk_score is not None
        and (li.risk_score is None or float(li.risk_score) > pref.max_risk_score)
    ):
        return False

    if pref.brands:
        brand = (vehicle.brand if vehicle else None) or ""
        if brand.lower() not in {b.lower() for b in pref.brands}:
            return False
    if pref.fuel and (snap.fuel or "").lower() != pref.fuel.lower():
        return False
    if pref.transmission and (snap.transmission or "").lower() != pref.transmission.lower():
        return False
    if (
        pref.max_mileage is not None
        and (snap.mileage is None or snap.mileage > pref.max_mileage)
    ):
        return False
    if (
        pref.year_min is not None
        and (snap.year is None or snap.year < pref.year_min)
    ):
        return False

    if pref.region == "ES" and li.country != "ES":
        return False
    return not (pref.region == "EU" and (li.country or "") not in _EU_COUNTRIES)


def _build_notification(li: Listing, vehicle: Vehicle | None, snap: LatestPrice) -> tuple[str, dict]:
    brand = vehicle.brand if vehicle else None
    model = vehicle.model if vehicle else None
    title = " ".join(p for p in (brand, model) if p) or f"Anuncio {li.id}"
    body = {
        "brand": brand,
        "model": model,
        "year": snap.year,
        "country": li.country,
        "price": float(snap.price) if snap.price is not None else None,
        "margin": li.margin,
        "net_margin": li.net_margin,
        "sale_value_es": li.predicted_price_es,
        "total_cost_es": li.total_cost_es,
        "text_signals": li.text_signals,
        "risk_score": float(li.risk_score) if li.risk_score is not None else None,
        "url": li.url,
        "listing_id": li.id,
    }
    return title, body


# Sin ninguno de estos filtros la cuenta no ha dicho qué busca: solo oportunidades.
_FILTERS = (
    "max_purchase_price", "max_total_cost", "min_profit", "min_roi", "min_bargain_score",
    "max_risk_score", "brands", "fuel", "transmission", "max_mileage", "year_min", "region",
)  # fmt: skip


def ensure_preference(session: Session, user_key: str) -> AlertPreference:
    pref = session.scalar(select(AlertPreference).where(AlertPreference.user_key == user_key))
    if pref is None:
        pref = AlertPreference(user_key=user_key)
        session.add(pref)
        session.flush()
    return pref


def _live_ads(session: Session, build_conditions) -> list[tuple[Listing, Vehicle | None, LatestPrice]]:
    """Anuncios activos que cumplen lo pedido, con los datos de su último snapshot."""
    latest = latest_snapshots()
    rows = session.execute(
        select(
            Listing,
            Vehicle,
            latest.c.price,
            latest.c.mileage,
            *(own_field(latest.c.raw_data, name) for name in ("year", "fuel", "transmission")),
        )
        .options(defer(Listing.market_analysis))
        .join(latest, latest.c.listing_id == Listing.id)
        .outerjoin(Vehicle, Vehicle.id == Listing.vehicle_id)
        .where(Listing.status == ListingStatus.ACTIVE, *build_conditions(latest))
    )
    return [(listing, vehicle, LatestPrice(*own)) for listing, vehicle, *own in rows]


class _Notifier:
    """Añade avisos a una cuenta sin repetir ninguno."""

    def __init__(self, session: Session, pref: AlertPreference, result: EvalResult) -> None:
        self._session, self._pref, self._result = session, pref, result
        # Con la campana y el email apagados, un móvil suscrito sigue queriendo los avisos.
        self._wanted = (
            pref.notify_web
            or pref.notify_email
            or session.scalar(select(exists().where(PushSubscription.user_key == pref.user_key)))
        )
        sent = session.execute(
            select(Notification.listing_id, Notification.body["price"].astext).where(
                Notification.preference_id == pref.id
            )
        )
        # Precios de los que ya se ha avisado, por anuncio.
        self._sent: dict[int, set[float | None]] = {}
        for listing_id, price in sent:
            self._sent.setdefault(listing_id, set()).add(float(price) if price else None)

    def knows(self, listing: Listing) -> bool:
        return listing.id in self._sent

    def add(self, listing: Listing, vehicle: Vehicle | None, snap: LatestPrice, *, kind: str, **extra) -> None:
        self._result.matched += 1
        price = float(snap.price) if snap.price is not None else None
        if self.knows(listing) and (kind == "deal" or price in self._sent[listing.id]):
            self._result.deduped += 1
            return
        if not self._wanted:
            return
        title, body = _build_notification(listing, vehicle, snap)
        self._session.add(
            Notification(
                preference_id=self._pref.id,
                listing_id=listing.id,
                event="new" if kind == "deal" else f"price:{snap.price}",
                title=title,
                body=body | {"kind": kind} | extra,
                status=NotificationStatus.PENDING.value,
            )
        )
        self._sent.setdefault(listing.id, set()).add(price)
        self._result.notified += 1


def _notify_deals(session: Session, pref: AlertPreference, notifier: _Notifier) -> None:
    """Coches que cumplen las preferencias de la cuenta."""

    def conditions(_latest):
        # La base filtra lo que nunca avisaría: solo viajan los anuncios limpios.
        yield Listing.is_historical.is_(False)
        yield Listing.duplicate_of_id.is_(None)
        yield Listing.needs_review.is_(False)
        yield Listing.text_signals.contains({"deal_eligible": True})
        yield or_(
            Listing.market_analysis.is_(None),
            ~Listing.market_analysis.contains({"warnings": ["suspicious_price"]}),
        )
        if all(getattr(pref, name) in (None, []) for name in _FILTERS):
            yield Listing.net_margin >= settings.min_net_margin

    for listing, vehicle, snap in _live_ads(session, conditions):
        if _matches(pref, listing, vehicle, snap):
            notifier.add(listing, vehicle, snap, kind="deal")


def _notify_searches(session: Session, searches: list[SavedSearch], notifier: _Notifier) -> None:
    """Coches que han aparecido o cambiado de precio desde que se guardó la búsqueda."""
    for search in searches:
        repriced = exists().where(
            ListingEvent.listing_id == Listing.id,
            ListingEvent.event_type == ListingEventType.PRICE_CHANGED,
            ListingEvent.event_timestamp > search.notify_since,
        )
        fresh = or_(Listing.first_seen_at > search.notify_since, repriced)
        filters = search_filters(search.filters or {})
        for listing, vehicle, snap in _live_ads(
            session,
            lambda latest, filters=filters, fresh=fresh: [
                fresh,
                *build_conditions(latest, status=ListingStatus.ACTIVE, **filters),
            ],
        ):
            is_new = listing.first_seen_at > search.notify_since and not notifier.knows(listing)
            notifier.add(listing, vehicle, snap, kind="search", search=search.name, is_new=is_new)


def _notify_favorites(session: Session, user_key: str, notifier: _Notifier) -> None:
    """Favoritos cuyo último cambio de precio ha sido una bajada."""
    last_change = (
        select(ListingEvent.listing_id, ListingEvent.old_value, ListingEvent.new_value)
        .join(FavoriteListing, FavoriteListing.listing_id == ListingEvent.listing_id)
        .where(
            FavoriteListing.user_key == user_key,
            ListingEvent.event_type == ListingEventType.PRICE_CHANGED,
            ListingEvent.event_timestamp > FavoriteListing.created_at,
        )
        .distinct(ListingEvent.listing_id)
        .order_by(
            ListingEvent.listing_id, ListingEvent.event_timestamp.desc(), ListingEvent.id.desc()
        )
    )
    drops = {
        listing_id: Decimal(old["price"])
        for listing_id, old, new in session.execute(last_change)
        if Decimal(new["price"]) < Decimal(old["price"])
    }
    if not drops:
        return
    for listing, vehicle, snap in _live_ads(session, lambda _latest: [Listing.id.in_(drops)]):
        old_price = float(drops[listing.id])
        notifier.add(listing, vehicle, snap, kind="price_drop", old_price=old_price)


def evaluate_alerts(session: Session, user_key: str) -> EvalResult:
    """Avisos nuevos de una cuenta: sus preferencias, búsquedas guardadas y favoritos."""
    result = EvalResult()
    pref = ensure_preference(session, user_key)
    searches = session.scalars(
        select(SavedSearch).where(SavedSearch.user_key == user_key, SavedSearch.notify.is_(True))
    ).all()
    has_favorites = session.scalar(select(exists().where(FavoriteListing.user_key == user_key)))
    result.checked = session.scalar(
        select(func.count(Listing.id)).where(
            Listing.status == ListingStatus.ACTIVE, Listing.is_historical.is_(False)
        )
    )
    notifier = _Notifier(session, pref, result)
    # De lo más concreto a lo más general: un coche avisa una vez, por su mejor motivo.
    if has_favorites:
        _notify_favorites(session, user_key, notifier)
    _notify_searches(session, searches, notifier)
    _notify_deals(session, pref, notifier)

    # La sesión no hace autoflush: sin esto, quien envía los emails no vería los avisos.
    session.flush()
    return result
