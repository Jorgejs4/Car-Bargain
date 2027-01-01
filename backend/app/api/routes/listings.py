"""Endpoints públicos de listings (Fase 4, API REST).

Regla del dashboard: por defecto solo `status='ACTIVE'`; nunca mezclar
datos live con históricos.
"""

import math
from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import require_internal_key
from app.db.session import get_db, get_read_db
from app.engines.resale_costs import TRANSFER_TAX
from app.models import Listing, ListingEvent, ListingEventType, ListingStatus
from app.schemas import ListingDetail, ListingListItem
from app.schemas.comparables import Comparables
from app.schemas.listing import ModelCount
from app.schemas.pagination import Page
from app.services import comparables, listings_query

Buyer = Literal["particular", "professional", "professional_no_vat_id"]

router = APIRouter(prefix="/api/v1/listings", tags=["listings"])


def listing_filters(
    brand: str | None = Query(None, description="Marca, sin distinguir mayúsculas (ej. BMW)"),
    model: str | None = Query(None, description="Modelo, coincidencia parcial (ej. 320d)"),
    variant: str | None = Query(None, description="Versión, coincidencia parcial"),
    country: str | None = Query(None, description="País (ISO 2, ej. DE)"),
    price_min: Decimal | None = Query(None, description="Precio mínimo (último snapshot)"),
    price_max: Decimal | None = Query(None, description="Precio máximo (último snapshot)"),
    mileage_max: int | None = Query(None, description="Kilómetros máximos (último snapshot)"),
    mileage_min: int | None = Query(None, description="Kilómetros mínimos (último snapshot)"),
    year_min: int | None = Query(None, description="Año mínimo del vehículo"),
    year_max: int | None = Query(None, description="Año máximo del vehículo"),
    fuel: str | None = Query(None, description="Combustible (ej. diesel)"),
    transmission: str | None = Query(None, description="Cambio (ej. automatic)"),
    seller_type: str | None = Query(None, description="Tipo de vendedor (dealer/private/commercial)"),
    source: str | None = Query(None, description="Fuente (ej. mobile_de)"),
    region: str | None = Query(None, description="Región: ES (España) o EU (resto de Europa)"),
    min_bargain_score: float | None = Query(None, description="Score de oportunidad mínimo (positivo = ganga)"),
    min_absolute_margin: float | None = Query(None, description="Margen absoluto mínimo en € (ahorro estimado)"),
    min_cross_border_margin: float | None = Query(None, description="Margen cross-border mínimo en € (ahorro tras importación)"),
    min_margin: float | None = Query(None, description="Margen mínimo en €: venta en España menos compra e importación"),
    min_net_margin: float | None = Query(
        None, description="Margen neto mínimo en €: el margen menos IVA, puesta a punto, garantía y venta"
    ),
    only_opportunities: bool = Query(
        False, description="Solo coches cuyo margen neto llega al mínimo configurado"
    ),
    buyer: Buyer | None = Query(None, description="Perfil de comprador con el que calcular el margen neto"),
    buyer_region: str | None = Query(None, max_length=2, description="Comunidad de quien compra"),
    min_days_on_sale: int | None = Query(None, ge=0, description="Días mínimos a la venta"),
    price_dropped: bool = Query(False, description="Solo anuncios que han bajado de precio"),
    is_historical: bool | None = Query(None, description="Solo históricos (Wayback) o solo live; por defecto se filtran históricos en ACTIVE"),
    needs_review: bool | None = Query(None, description="Filtrar por revisión manual pendiente"),
    only_clean: bool = Query(
        False,
        description="Solo anuncios con descripción analizada, sin problemas textuales ni daño visual",
    ),
) -> dict:
    return {
        "brand": brand,
        "model": model,
        "variant": variant,
        "country": country,
        "price_min": price_min,
        "price_max": price_max,
        "mileage_max": mileage_max,
        "mileage_min": mileage_min,
        "year_min": year_min,
        "year_max": year_max,
        "fuel": fuel,
        "transmission": transmission,
        "seller_type": seller_type,
        "source": source,
        "region": region,
        "min_bargain_score": min_bargain_score,
        "min_absolute_margin": min_absolute_margin,
        "min_cross_border_margin": min_cross_border_margin,
        "min_margin": min_margin,
        "min_net_margin": min_net_margin,
        "only_opportunities": only_opportunities,
        "buyer": buyer,
        "buyer_region": buyer_region if buyer_region in TRANSFER_TAX else None,
        "min_days_on_sale": min_days_on_sale,
        "price_dropped": price_dropped,
        "is_historical": is_historical,
        "needs_review": needs_review,
        "only_clean": only_clean,
    }


def _page(items: list[dict], total: int, page: int, page_size: int) -> Page[ListingListItem]:
    pages = math.ceil(total / page_size) if total else 0
    return Page[ListingListItem](items=items, total=total, page=page, page_size=page_size, pages=pages)


@router.get("", response_model=Page[ListingListItem], summary="Lista de listings paginada")
def list_listings(
    db: Session = Depends(get_read_db),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str | None = Query(default=ListingStatus.ACTIVE.value),
    sort_by: str = Query("last_seen", description="Campo: price, mileage, year, last_seen"),
    sort_order: str = Query("desc", description="asc o desc"),
    filters: dict = Depends(listing_filters),
) -> Page[ListingListItem]:
    if status == "ALL":
        requested_status = None
        filters["is_historical"] = False
    else:
        try:
            requested_status = ListingStatus(status) if status else ListingStatus.ACTIVE
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Estado inválido") from exc
    items, total = listings_query.list_listings(
        db, page=page, page_size=page_size, status=requested_status, sort_by=sort_by, sort_order=sort_order, **filters
    )
    return _page(items, total, page, page_size)


@router.get("/active", response_model=Page[ListingListItem], summary="Listings activos")
def active_listings(
    db: Session = Depends(get_read_db),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort_by: str = Query("last_seen", description="Campo: price, mileage, year, last_seen"),
    sort_order: str = Query("desc"),
    filters: dict = Depends(listing_filters),
) -> Page[ListingListItem]:
    items, total = listings_query.list_listings(
        db, page=page, page_size=page_size, status=ListingStatus.ACTIVE, sort_by=sort_by, sort_order=sort_order, **filters
    )
    return _page(items, total, page, page_size)


@router.get("/historical", response_model=Page[ListingListItem], summary="Histórico completo de ofertas")
def historical_listings(
    db: Session = Depends(get_read_db),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort_by: str = Query("last_seen", description="Campo: price, mileage, year, last_seen"),
    sort_order: str = Query("desc"),
    filters: dict = Depends(listing_filters),
) -> Page[ListingListItem]:
    """Todas las ofertas (cualquier status y fuente, incluidas las históricas).

    Es el archivo completo: live + Wayback, ACTIVE/STALE/REMOVED/SOLD.
    """
    items, total = listings_query.list_listings(
        db, page=page, page_size=page_size, status=None, sort_by=sort_by, sort_order=sort_order, **filters
    )
    return _page(items, total, page, page_size)


@router.get("/counts", summary="Anuncios por marca y modelo con los filtros puestos")
def listing_counts(
    db: Session = Depends(get_read_db),
    historical: bool = Query(False, description="Contar el archivo completo, como `/historical`"),
    filters: dict = Depends(listing_filters),
) -> list[ModelCount]:
    status = None if historical else ListingStatus.ACTIVE
    return listings_query.model_counts(db, status=status, **filters)


@router.get("/{listing_id}", response_model=ListingDetail, summary="Detalle de un listing")
def get_listing(
    listing_id: int,
    buyer: Buyer | None = Query(None),
    buyer_region: str | None = Query(None, max_length=2),
    db: Session = Depends(get_read_db),
) -> ListingDetail:
    detail = listings_query.get_listing_detail(
        db, listing_id, buyer, buyer_region if buyer_region in TRANSFER_TAX else None
    )
    if detail is None:
        raise HTTPException(status_code=404, detail="Listing no encontrado")
    return ListingDetail.model_validate(detail)


@router.get("/{listing_id}/comparables", response_model=Comparables, summary="Coches comparados")
def get_comparables(listing_id: int, db: Session = Depends(get_read_db)) -> dict:
    found = comparables.listing_comparables(db, listing_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Listing no encontrado")
    return found


@router.patch(
    "/{listing_id}/status",
    response_model=ListingDetail,
    summary="Cambiar manualmente el estado (requiere clave interna)",
    dependencies=[Depends(require_internal_key)],
)
def update_listing_status(
    listing_id: int,
    status: ListingStatus = Body(..., embed=True),
    db: Session = Depends(get_db),
) -> ListingDetail:
    """Cambia el estado y registra el evento.

    Exige la clave interna y no una sesión: el registro es abierto, así que
    cualquiera podría crear una cuenta y retirar anuncios.
    """
    listing = db.get(Listing, listing_id)
    if listing is None:
        raise HTTPException(status_code=404, detail="Listing no encontrado")
    old = listing.status
    listing.status = status
    if status == ListingStatus.ACTIVE:
        listing.is_historical = False
    db.add(ListingEvent(
        listing_id=listing.id,
        event_type=ListingEventType.STATUS_CHANGED,
        event_timestamp=datetime.now(timezone.utc),
        old_value={"status": old.value},
        new_value={"status": status.value, "manual": True},
    ))
    db.commit()
    return ListingDetail.model_validate(listings_query.get_listing_detail(db, listing_id))
