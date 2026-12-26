"""Motor de alertas (Fase 10): evalúa listings ACTIVE contra las preferencias.

Un listing genera notificación solo si cumple TODOS los filtros configurados
(presupuesto, rentabilidad, técnicos, región). Dedupe por `(preference_id,
listing_id)`: un deal nuevo se notifica una vez.
"""

import logging
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from app.models import (
    AlertPreference,
    Listing,
    ListingSnapshot,
    ListingStatus,
    Notification,
    NotificationStatus,
    Vehicle,
)
from app.services.deal_filters import is_clean_deal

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
    price: Decimal | None
    mileage: int | None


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
        and (li.absolute_margin is None or li.absolute_margin < pref.min_profit)
    ):
        return False
    if pref.min_roi is not None:
        if li.absolute_margin is None or price <= 0:
            return False
        roi = li.absolute_margin / price
        if roi < pref.min_roi:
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
    if pref.fuel and (not vehicle or (vehicle.fuel or "").lower() != pref.fuel.lower()):
        return False
    if pref.transmission and (not vehicle or (vehicle.transmission or "").lower() != pref.transmission.lower()):
        return False
    if (
        pref.max_mileage is not None
        and (snap.mileage is None or snap.mileage > pref.max_mileage)
    ):
        return False
    if (
        pref.year_min is not None
        and (vehicle is None or vehicle.year is None or vehicle.year < pref.year_min)
    ):
        return False

    if pref.region == "ES" and li.country != "ES":
        return False
    return not (pref.region == "EU" and (li.country or "") not in _EU_COUNTRIES)


def _build_notification(pref: AlertPreference, li: Listing, vehicle: Vehicle | None, snap: LatestPrice) -> tuple[str, dict]:
    brand = vehicle.brand if vehicle else None
    model = vehicle.model if vehicle else None
    title = " ".join(p for p in (brand, model) if p) or f"Anuncio {li.id}"
    body = {
        "brand": brand,
        "model": model,
        "year": vehicle.year if vehicle else None,
        "country": li.country,
        "price": float(snap.price) if snap.price is not None else None,
        "absolute_margin": li.absolute_margin,
        "bargain_score": li.bargain_score,
        "cross_border_margin": li.cross_border_margin,
        "total_cost_es": li.total_cost_es,
        "text_signals": li.text_signals,
        "risk_score": float(li.risk_score) if li.risk_score is not None else None,
        "url": li.url,
        "listing_id": li.id,
    }
    return title, body


def evaluate_alerts(session: Session, user_key: str) -> EvalResult:
    """Evalúa todos los listings ACTIVE contra las preferencias del usuario."""
    result = EvalResult()

    pref = session.scalar(select(AlertPreference).where(AlertPreference.user_key == user_key))
    if pref is None:
        return result

    live = (Listing.status == ListingStatus.ACTIVE, Listing.is_historical.is_(False))
    result.checked = session.scalar(select(func.count(Listing.id)).where(*live)) or 0

    latest = (
        select(ListingSnapshot.listing_id, ListingSnapshot.price, ListingSnapshot.mileage)
        .distinct(ListingSnapshot.listing_id)
        .order_by(ListingSnapshot.listing_id, ListingSnapshot.scraped_at.desc())
        .subquery()
    )
    # La base filtra lo que nunca avisaría: solo viajan los anuncios limpios.
    candidates = session.execute(
        select(Listing, Vehicle, latest.c.price, latest.c.mileage)
        .options(defer(Listing.market_analysis))
        .join(latest, latest.c.listing_id == Listing.id)
        .outerjoin(Vehicle, Vehicle.id == Listing.vehicle_id)
        .where(
            *live,
            Listing.needs_review.is_(False),
            Listing.text_signals.contains({"deal_eligible": True}),
        )
    ).all()
    already_notified = set(
        session.scalars(
            select(Notification.listing_id).where(Notification.preference_id == pref.id)
        )
    )

    for li, vehicle, price, mileage in candidates:
        snap = LatestPrice(price=price, mileage=mileage)
        if not _matches(pref, li, vehicle, snap):
            continue
        result.matched += 1

        if li.id in already_notified:
            result.deduped += 1
            continue

        title, body = _build_notification(pref, li, vehicle, snap)
        if not pref.notify_web and not pref.notify_email:
            continue
        session.add(
            Notification(
                preference_id=pref.id,
                listing_id=li.id,
                title=title,
                body=body,
                status=NotificationStatus.PENDING.value,
            )
        )
        result.notified += 1

    # La sesión no hace autoflush: sin esto, quien envía los emails no vería los avisos.
    session.flush()
    return result
