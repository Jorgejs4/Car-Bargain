"""Rehace el análisis de texto cuando cambian las reglas.

Usa el texto ya guardado: no vuelve a pedir las fichas a los portales ni encola una
tarea por anuncio, que gastarían cuota de Redis.
"""

from scrapers.base.condition import (
    ANALYZER_VERSION,
    extract_condition_signals,
    languages_for_country,
)
from scrapers.base.detail import html_to_text, seller_text
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models import Listing, ListingSnapshot, ListingStatus
from app.services.photo_analysis import evaluate_damage_risk

_BLOCK = 2_000
# Lo que dice cómo se leyó la ficha, no lo que dice su texto.
_KEPT = (
    "source",
    "detail_fetched",
    "detail_outdated",
    "detail_fetch_status",
    "specs_read",
    "offer_checked",
)


def reanalyze_stored_text(session: Session) -> int:
    """Devuelve cuántos anuncios se han reanalizado. El commit lo decide el llamador."""
    ids = list(
        session.scalars(
            select(Listing.id).where(
                Listing.status.in_([ListingStatus.ACTIVE, ListingStatus.STALE]),
                Listing.is_historical.is_(False),
                func.coalesce(Listing.text_signals["analyzer_version"].astext, "") != ANALYZER_VERSION,
                Listing.text_signals["analyzer_version"].astext.is_not(None),
            )
        )
    )
    done = 0
    for start in range(0, len(ids), _BLOCK):
        rows = session.execute(
            select(
                Listing.id,
                Listing.country,
                Listing.text_signals,
                Listing.photo_signals,
                ListingSnapshot.title,
                ListingSnapshot.description,
                ListingSnapshot.seller_comment,
            )
            .join(ListingSnapshot, ListingSnapshot.listing_id == Listing.id)
            .where(Listing.id.in_(ids[start : start + _BLOCK]))
            .distinct(Listing.id)
            .order_by(Listing.id, ListingSnapshot.scraped_at.desc(), ListingSnapshot.id.desc())
        ).all()
        block = []
        for row in rows:
            old = row.text_signals
            description = html_to_text(seller_text(row.description))
            signals = extract_condition_signals(
                "\n".join(p for p in (row.title, description, seller_text(row.seller_comment)) if p),
                lang=languages_for_country(row.country),
                title=row.title,
                description=description,
                declared=old.get("declared"),
            )
            signals.update({key: old[key] for key in _KEPT if key in old})
            risk, needs_review = evaluate_damage_risk(row.photo_signals, signals)
            block.append(
                {"id": row.id, "text_signals": signals, "risk_score": risk, "needs_review": needs_review}
            )
        if block:
            session.execute(update(Listing), block)
            done += len(block)
    return done
