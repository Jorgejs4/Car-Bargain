"""Consultas de lectura para la API REST (Fase 4).

Solo lectura y solo para el dashboard: por defecto se filtran listings
`ACTIVE` (regla del dominio: no mezclar datos live con históricos). Los
filtros de precio/km operan sobre el último snapshot de cada listing.
"""

import math
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import Float, Integer, asc, case, cast, desc, func, or_, select, true
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.engines.offer import offer_terms
from app.engines.resale_costs import estimate_resale
from app.engines.valuation import IMPOSSIBLE_PRICE
from app.models import Listing, ListingSnapshot, ListingStatus, Vehicle
from app.schemas.listing_event import ListingEventRead
from app.schemas.listing_snapshot import ListingSnapshotRead
from app.schemas.photo_analysis import PhotoAnalysisRead
from app.schemas.vehicle import VehicleRead
from app.services.cash_price import cash_history
from app.services.ingest import latest_photos
from app.services.photo_analysis import is_warning

PAGE_SIZE_DEFAULT = 20
PAGE_SIZE_MAX = 100

# El vehículo emparejado agrupa anuncios de hasta un año y un kW de diferencia, con
# versiones y emisiones distintas: lo que dice el propio anuncio manda.
_OWN_FIELDS = {
    "variant": None,
    "year": Integer,
    "fuel": None,
    "transmission": None,
    "power_kw": Float,
    "co2_g_km": Float,
}


def own_field(raw_data, name: str):
    """Dato del coche según su anuncio; si no lo trae, el del vehículo emparejado."""
    own, column, kind = raw_data[name].astext, getattr(Vehicle, name), _OWN_FIELDS[name]
    return func.coalesce(cast(own, kind), cast(column, kind)) if kind else func.coalesce(own, column)


_MAX_DAYS_ON_SALE = 36_500  # un número mayor desbordaría la fecha


def price_is_possible():
    """Fuera de la web lo que el motor ha marcado como precio imposible."""
    return func.coalesce(Listing.market_analysis["excluded"].astext, "") != IMPOSSIBLE_PRICE


def _on_sale_since():
    """Publicación según el portal; si no la da, la primera vez que se vio."""
    return func.coalesce(Listing.published_at, Listing.first_seen_at)


def _on_sale_until():
    """Un anuncio que ya no está activo dejó de contar cuando se vio por última vez."""
    return case((Listing.status == ListingStatus.ACTIVE, func.now()), else_=Listing.last_seen_at)


def _price_drop(latest):
    return Listing.initial_price - latest.c.price


_SORT_COLUMNS = {
    "net_margin": lambda latest: Listing.net_margin,
    "days_on_sale": lambda latest: _on_sale_until() - _on_sale_since(),
    "price_drop": _price_drop,
    "margin": lambda latest: Listing.margin,
    "roi": lambda latest: Listing.roi,
    "price": lambda latest: latest.c.price,
    "mileage": lambda latest: latest.c.mileage,
    "year": lambda latest: own_field(latest.c.raw_data, "year"),
    "last_seen": lambda latest: Listing.last_seen_at,
    "bargain": lambda latest: Listing.bargain_score,
    "absolute_margin": lambda latest: Listing.absolute_margin,
    "cross_border": lambda latest: Listing.cross_border_margin,
    "total_cost": lambda latest: func.coalesce(Listing.total_cost_es, latest.c.price),
}


def _net_margin(buyer: str | None, region: str | None = None):
    """Margen neto para un perfil y una comunidad; los configurados ya son columna."""
    buyer = buyer or settings.buyer_profile
    base = (
        Listing.net_margin
        if buyer == settings.buyer_profile
        else cast(Listing.market_analysis["profiles"][buyer]["net_margin"].astext, Float)
    )
    if not region or region == settings.buyer_region:
        return base
    # Solo se guardan las comunidades donde cambia.
    return func.coalesce(cast(Listing.market_analysis["regions"][region][buyer].astext, Float), base)


def _for_buyer(listing: Listing, buyer: str | None, region: str | None = None) -> dict:
    """Costes, margen y rentabilidad del anuncio para quien lo mira."""
    buyer = buyer or settings.buyer_profile
    analysis = listing.market_analysis or {}
    net = listing.net_margin
    if buyer != settings.buyer_profile:
        net = ((analysis.get("profiles") or {}).get(buyer) or {}).get("net_margin")
    import_cost = listing.estimated_import_cost
    total_cost, margin, cross = listing.total_cost_es, listing.margin, listing.cross_border_margin
    changed = (analysis.get("regions") or {}).get(region) if region != settings.buyer_region else None
    if changed:
        net = changed.get(buyer, net)
        if "import_cost" in changed and import_cost is not None and total_cost is not None:
            extra = changed["import_cost"] - import_cost
            import_cost, total_cost = changed["import_cost"], round(total_cost + extra, 2)
            margin = None if margin is None else round(margin - extra, 2)
            cross = None if cross is None else round(cross - extra, 2)
    values = {
        "estimated_import_cost": import_cost,
        "total_cost_es": total_cost,
        "cross_border_margin": cross,
        "margin": margin,
        "net_margin": net,
    }
    if buyer == settings.buyer_profile and not changed:
        return values | {"roi": listing.roi}
    invested = (listing.predicted_price_es or 0) - (margin or 0)
    return values | {"roi": net / invested if net is not None and invested > 0 else None}


def latest_snapshots():
    """Último snapshot por listing (DISTINCT ON listing_id, ordenado por scraped_at desc)."""
    return (
        select(ListingSnapshot)
        .distinct(ListingSnapshot.listing_id)
        .order_by(
            ListingSnapshot.listing_id,
            ListingSnapshot.scraped_at.desc(),
            ListingSnapshot.id.desc(),
        )
        .subquery()
    )


def build_conditions(
    latest,
    *,
    brand=None,
    model=None,
    variant=None,
    country=None,
    price_min=None,
    price_max=None,
    mileage_max=None,
    mileage_min=None,
    year_min=None,
    year_max=None,
    fuel=None,
    transmission=None,
    seller_type=None,
    status=None,
    source=None,
    region=None,
    needs_review=None,
    only_clean=False,
    vehicle_id=None,
    is_historical=None,
    min_bargain_score=None,
    min_absolute_margin=None,
    min_cross_border_margin=None,
    min_margin=None,
    min_net_margin=None,
    only_opportunities=False,
    buyer=None,
    buyer_region=None,
    min_days_on_sale=None,
    price_dropped=False,
):
    conditions = [price_is_possible()]
    if vehicle_id is not None:
        conditions.append(Listing.vehicle_id == vehicle_id)
    if brand:
        conditions.append(_same_brand(brand))
    if model:
        conditions.append(Vehicle.model.ilike(f"%{model}%"))
    if variant:
        # El desplegable ofrece las versiones de los vehículos, no las de cada anuncio.
        conditions.append(
            or_(
                Vehicle.variant.ilike(f"%{variant}%"),
                latest.c.raw_data["variant"].astext.ilike(f"%{variant}%"),
            )
        )
    # Un coche anunciado en varias ciudades sale una sola vez.
    conditions.append(Listing.duplicate_of_id.is_(None))
    if country:
        conditions.append(Listing.country == country.upper())
    if price_min is not None:
        conditions.append(latest.c.price >= Decimal(str(price_min)))
    if price_max is not None:
        conditions.append(latest.c.price <= Decimal(str(price_max)))
    if mileage_max is not None:
        conditions.append(latest.c.mileage <= mileage_max)
    if mileage_min is not None:
        conditions.append(latest.c.mileage >= mileage_min)
    if year_min is not None:
        conditions.append(own_field(latest.c.raw_data, "year") >= year_min)
    if year_max is not None:
        conditions.append(own_field(latest.c.raw_data, "year") <= year_max)
    if fuel:
        conditions.append(own_field(latest.c.raw_data, "fuel") == fuel)
    if transmission:
        conditions.append(own_field(latest.c.raw_data, "transmission") == transmission)
    if seller_type:
        conditions.append(Listing.seller_type == seller_type)
    if status is not None:
        conditions.append(Listing.status == status)
    if source:
        conditions.append(Listing.source == source)
    if is_historical is not None:
        conditions.append(Listing.is_historical.is_(is_historical))
    elif status == ListingStatus.ACTIVE:
        conditions.append(Listing.is_historical.is_(False))
    if region:
        _eu_codes = {"DE", "FR", "IT", "NL", "BE", "AT", "LU"}
        if region.upper() == "ES":
            conditions.append(Listing.country == "ES")
        elif region.upper() == "EU":
            conditions.append(Listing.country.in_(_eu_codes))
    if needs_review is not None:
        conditions.append(Listing.needs_review == needs_review)
    if only_clean:
        # Solo entra en la pestaña de chollos una oferta con descripción
        # analizada, sin problema textual explícito, sin daño visual y sin
        # revisión pendiente. Los anuncios sin análisis quedan unknown.
        text_signals = Listing.text_signals
        conditions.extend(
            [
                Listing.needs_review.is_(False),
                text_signals.is_not(None),
                text_signals.contains({"deal_eligible": True}),
                or_(
                    Listing.photo_signals.is_(None),
                    ~Listing.photo_signals.contains({"has_visible_damage": True}),
                ),
            ]
        )
        # El motor solo da margen con comparables suficientes y precio creíble.
        # Antes se exigían 3 anuncios con la ficha técnica idéntica, algo que
        # casi nunca ocurre y dejaba vacías las listas de oportunidades.
        conditions.append(
            or_(Listing.absolute_margin.is_not(None), Listing.cross_border_margin.is_not(None))
        )
    if min_bargain_score is not None:
        conditions.append(Listing.bargain_score >= min_bargain_score)
    if min_absolute_margin is not None:
        conditions.append(Listing.absolute_margin >= min_absolute_margin)
    if min_cross_border_margin is not None:
        conditions.append(Listing.cross_border_margin >= min_cross_border_margin)
    if min_margin is not None:
        conditions.append(Listing.margin >= min_margin)
    if min_net_margin is not None:
        conditions.append(_net_margin(buyer, buyer_region) >= min_net_margin)
    if only_opportunities:
        conditions.append(_net_margin(buyer, buyer_region) >= settings.min_net_margin)
    if min_days_on_sale is not None:
        conditions.append(
            _on_sale_until() - _on_sale_since()
            >= timedelta(days=min(int(min_days_on_sale), _MAX_DAYS_ON_SALE))
        )
    if price_dropped:
        conditions.append(_price_drop(latest) > 0)
    return conditions


def model_counts(session: Session, *, status: ListingStatus | None, **filters) -> list[dict]:
    """Cuántos anuncios deja cada marca y modelo con el resto de filtros puestos.

    Una sola consulta: la web suma los de cada marca.
    """
    latest = latest_snapshots()
    filters.update(brand=None, model=None, variant=None)
    brand, model = func.lower(Vehicle.brand), func.lower(Vehicle.model)
    rows = session.execute(
        select(brand, model, func.count())
        .select_from(Listing)
        .outerjoin(latest, latest.c.listing_id == Listing.id)
        .join(Vehicle, Vehicle.id == Listing.vehicle_id)
        .where(*build_conditions(latest, status=status, **filters))
        .group_by(brand, model)
    )
    return [{"brand": b, "model": m, "count": n} for b, m, n in rows]


def _comparables(listing: Listing) -> int:
    """Anuncios en los que se apoya el valor del coche en su mercado."""
    analysis = listing.market_analysis or {}
    if analysis.get("own_basis") == "local":
        return analysis["markets"][listing.country.upper()]["comparables"]
    if analysis.get("own_basis") == "europe":
        return analysis["europe"]["comparables"]
    return 0


def _item(
    listing: Listing,
    vehicle: Vehicle | None,
    *,
    price,
    currency,
    mileage,
    title,
    condition_signals,
    image_urls,
    financed_price,
    own: dict,
    buyer: str | None = None,
    region: str | None = None,
) -> dict:
    """Monta una fila de lista a partir del listing, su vehículo y su último snapshot."""
    comparison_count = _comparables(listing)
    since = listing.published_at or listing.first_seen_at
    # Uno retirado dejó de estar a la venta la última vez que se vio.
    until = datetime.now(timezone.utc)
    if listing.status != ListingStatus.ACTIVE and listing.last_seen_at:
        until = listing.last_seen_at
    drop = listing.initial_price - price if listing.initial_price is not None and price is not None else 0
    if listing.is_historical:
        archive_reason = "Anuncio procedente de histórico"
    elif listing.status == ListingStatus.SOLD:
        archive_reason = "Marcado como vendido"
    elif listing.status in (ListingStatus.STALE, ListingStatus.REMOVED):
        archive_reason = "No localizado recientemente en la fuente"
    elif listing.predicted_price is None:
        archive_reason = "No hay suficientes unidades para comparar"
    else:
        archive_reason = None
    return {
        "id": listing.id,
        "source": listing.source,
        "source_listing_id": listing.source_listing_id,
        "url": listing.url,
        "seller_type": listing.seller_type,
        "country": listing.country,
        "status": listing.status,
        "is_historical": listing.is_historical,
        "brand": vehicle.brand if vehicle else None,
        "model": vehicle.model if vehicle else None,
        "generation": vehicle.generation if vehicle else None,
        **{name: own[name] for name in _OWN_FIELDS if name != "co2_g_km"},
        "title": title,
        "price": price,
        "financed_price": financed_price,
        "currency": currency,
        "mileage": mileage,
        "image_urls": [str(url) for url in image_urls or [] if url],
        "comparison_count": comparison_count,
        "archive_reason": archive_reason,
        "condition_signals": condition_signals,
        "photo_signals": listing.photo_signals,
        "text_signals": listing.text_signals,
        "needs_review": listing.needs_review,
        "risk_score": listing.risk_score,
        "bargain_score": listing.bargain_score,
        "absolute_margin": listing.absolute_margin,
        "predicted_price": listing.predicted_price,
        "predicted_price_es": listing.predicted_price_es,
        **_for_buyer(listing, buyer, region),
        "buyer": buyer or settings.buyer_profile,
        "cross_border_score": listing.cross_border_score,
        "first_seen_at": listing.first_seen_at,
        "last_seen_at": listing.last_seen_at,
        "published_at": listing.published_at,
        "days_on_sale": max((until - since).days, 0),
        "initial_price": listing.initial_price,
        "price_drop": drop if drop > 0 else None,
    }


def list_listings(
    session: Session,
    *,
    page: int = 1,
    page_size: int = PAGE_SIZE_DEFAULT,
    sort_by: str = "last_seen",
    sort_order: str = "desc",
    **filters,
) -> tuple[list[dict], int]:
    """Devuelve `(items, total)` de listings filtrados y paginados.

    Por defecto solo `status='ACTIVE'` y excluye históricos (regla del
    dashboard: no mezclar datos live con históricos). Pasar `status=None` para
    incluir cualquier estado, o `is_historical=True` para el archivo histórico.
    """
    # Primero se eligen los anuncios de la página, solo con su identificador, y después se
    # leen sus datos: ordenar todos los activos con sus análisis y fotos tardaba medio segundo.
    latest = latest_snapshots()
    buyer = filters.get("buyer")
    if sort_by == "net_margin":
        sort_col = _net_margin(buyer, filters.get("buyer_region"))
    else:
        sort_col = _SORT_COLUMNS.get(sort_by, _SORT_COLUMNS["last_seen"])(latest)
    matches = (
        # El total viaja con las filas: la base está en otro continente y cada consulta
        # suelta cuesta unos 90 ms.
        select(Listing.id, sort_col.label("sort_key"), func.count().over().label("total"))
        # PostgreSQL descarta estas uniones cuando ni el filtro ni el orden las usan.
        .outerjoin(latest, latest.c.listing_id == Listing.id)
        .outerjoin(Vehicle, Vehicle.id == Listing.vehicle_id)
        .where(*build_conditions(latest, **filters))
    )

    def ordered(query, key, listing_id):
        return query.order_by((desc(key) if sort_order == "desc" else asc(key)).nullslast(), listing_id.desc())

    chosen = (
        ordered(matches, sort_col, Listing.id).limit(page_size).offset((page - 1) * page_size).subquery()
    )
    snapshot = (
        select(ListingSnapshot)
        .where(ListingSnapshot.listing_id == chosen.c.id)
        .order_by(ListingSnapshot.scraped_at.desc(), ListingSnapshot.id.desc())
        .limit(1)
        .lateral()
    )
    rows = session.execute(
        ordered(
            select(
                Listing,
                Vehicle,
                snapshot.c.price,
                snapshot.c.currency,
                snapshot.c.mileage,
                snapshot.c.title,
                snapshot.c.condition_signals,
                latest_photos(Listing.id).label("image_urls"),
                snapshot.c.raw_data["financed_price"].label("financed_price"),
                *(own_field(snapshot.c.raw_data, name).label(name) for name in _OWN_FIELDS),
                chosen.c.total,
            )
            .select_from(chosen)
            .join(Listing, Listing.id == chosen.c.id)
            .outerjoin(snapshot, true())
            .outerjoin(Vehicle, Vehicle.id == Listing.vehicle_id),
            chosen.c.sort_key,
            Listing.id,
        )
    ).all()
    if rows:
        total = rows[0].total
    elif page > 1:  # página fuera de rango: sin filas no hay total
        total = session.scalar(select(func.count()).select_from(matches.subquery())) or 0
    else:
        total = 0

    items = [
        _item(
            row.Listing,
            row.Vehicle,
            price=row.price,
            currency=row.currency,
            mileage=row.mileage,
            title=row.title,
            condition_signals=row.condition_signals,
            image_urls=row.image_urls,
            financed_price=row.financed_price,
            own=row._mapping,
            buyer=buyer,
            region=filters.get("buyer_region"),
        )
        for row in rows
    ]
    return items, int(total)


def get_listing_detail(
    session: Session, listing_id: int, buyer: str | None = None, region: str | None = None
) -> dict | None:
    """Detalle completo de un listing o `None` si no existe."""
    listing = session.scalar(
        select(Listing)
        .options(
            selectinload(Listing.vehicle),
            selectinload(Listing.snapshots),
            selectinload(Listing.events),
            selectinload(Listing.photo_analyses),
        )
        .where(Listing.id == listing_id)
    )
    if listing is None or (listing.market_analysis or {}).get("excluded") == IMPOSSIBLE_PRICE:
        return None

    latest = max(listing.snapshots, key=lambda s: (s.scraped_at, s.id), default=None)
    raw_data = (latest.raw_data if latest else None) or {}
    own = {
        name: raw_data[name] if raw_data.get(name) is not None else getattr(listing.vehicle, name, None)
        for name in _OWN_FIELDS
    }
    data = _item(
        listing,
        listing.vehicle,
        price=latest.price if latest else None,
        currency=latest.currency if latest else None,
        mileage=latest.mileage if latest else None,
        title=latest.title if latest else None,
        condition_signals=latest.condition_signals if latest else None,
        image_urls=session.scalar(select(latest_photos(listing_id))),
        financed_price=raw_data.get("financed_price"),
        own=own,
        buyer=buyer,
        region=region,
    )
    data["vehicle"] = (
        VehicleRead.model_validate(listing.vehicle).model_dump() | own if listing.vehicle else None
    )
    data["current_snapshot"] = (
        ListingSnapshotRead.model_validate(latest).model_dump() if latest else None
    )
    snapshots = sorted(listing.snapshots, key=lambda s: (s.scraped_at, s.id))
    data["snapshots"] = [
        ListingSnapshotRead.model_validate(s).model_dump()
        | {"price": float(price) if price is not None else None}
        for s, price in zip(snapshots, cash_history(snapshots), strict=True)
    ]
    data["events"] = [
        ListingEventRead.model_validate(e).model_dump()
        for e in sorted(listing.events, key=lambda e: e.event_timestamp, reverse=True)
    ]
    data["photo_analyses"] = [
        PhotoAnalysisRead.model_validate(p).model_dump()
        for p in sorted(listing.photo_analyses, key=lambda p: p.id)
        if is_warning(p.label)
    ]

    data["market_analysis"] = _analysis_for(listing, data, buyer, region)
    if listing.country and not listing.is_historical:
        data["offer"] = offer_terms(
            sale_price=listing.predicted_price_es,
            country=listing.country,
            co2_g_km=float(own["co2_g_km"]) if own["co2_g_km"] is not None else None,
            fuel=own["fuel"],
            year=int(own["year"]) if own["year"] is not None else None,
            seller_fees=(listing.text_signals or {}).get("seller_fees") or 0.0,
        )
    data["also_listed_in"] = _also_listed_in(session, listing)

    # Import breakdown para listings no-ES
    from app.engines.import_costs import estimate_import

    if listing.country and listing.country != "ES" and latest and latest.price:
        estimate = estimate_import(
            source_country=listing.country,
            target_country="ES",
            price_eur=float(latest.price),
            co2_g_km=float(own["co2_g_km"]) if own["co2_g_km"] is not None else None,
            fuel=own["fuel"],
            year=own["year"],
            region=region or settings.buyer_region,
        )
        data["import_breakdown"] = {
            "source_country": estimate.source_country,
            "transport_cost": estimate.transport_cost,
            "registration_tax": estimate.registration_tax,
            "itv_inspection": estimate.itv_inspection,
            "registration_fees": estimate.registration_fees,
            "total_import_cost": estimate.total_import_cost,
            "total_cost_es": float(latest.price)
            + ((listing.text_signals or {}).get("seller_fees") or 0.0)
            + estimate.total_import_cost,
            "rules_version": estimate.rules_version,
        }

    # Estadísticas de mercado del vehículo
    if listing.vehicle_id is not None:
        market = vehicle_market(session, listing.vehicle_id)
        data["market"] = market

    return data


def _analysis_for(listing: Listing, data: dict, buyer: str | None, region: str | None) -> dict | None:
    """El análisis guardado, con los gastos de reventa e importación de quien lo mira."""
    analysis = listing.market_analysis
    other_region = region and region != settings.buyer_region
    if not analysis or (data["buyer"] == settings.buyer_profile and not other_region):
        return analysis
    chosen = (analysis.get("profiles") or {}).get(data["buyer"])
    if not chosen:
        return analysis
    costs = chosen["resale_costs"]
    sale, margin = listing.predicted_price_es, data["margin"]
    if other_region and sale is not None and margin is not None:
        import_cost = data["estimated_import_cost"] or 0.0
        fees = analysis.get("seller_fees") or 0.0
        imported = import_cost if listing.country != "ES" else 0.0
        costs = estimate_resale(
            sale_price=sale,
            purchase_price=sale - margin - imported - fees,
            buyer=data["buyer"],
            country=listing.country,
            private_seller=listing.seller_type == "private",
            import_cost=imported + fees,
            region=region,
        ).as_dict()
        destinations = [
            d | {"import_cost": import_cost, "total_cost": data["total_cost_es"], "margin": margin}
            if d["country"] == "ES" and d.get("import_cost") is not None
            else d
            for d in analysis.get("destinations") or []
        ]
        analysis = analysis | {"destinations": destinations}
    return analysis | {"resale_costs": costs}


def _also_listed_in(session: Session, listing: Listing) -> list[dict]:
    """Otros países donde se anuncia este mismo coche, con un enlace de cada uno."""
    shown = listing.duplicate_of_id or listing.id
    rows = session.execute(
        select(Listing.country, Listing.id, Listing.url)
        .distinct(Listing.country)
        .where(
            or_(Listing.id == shown, Listing.duplicate_of_id == shown),
            Listing.status == ListingStatus.ACTIVE,
            Listing.country != listing.country,
        )
        .order_by(Listing.country, Listing.id)
    )
    return [{"country": country, "id": id_, "url": url} for country, id_, url in rows]


def vehicle_detail(session: Session, vehicle_id: int) -> dict | None:
    """Vehículo con sus listings ACTIVE, o `None` si no existe."""
    vehicle = session.get(Vehicle, vehicle_id)
    if vehicle is None:
        return None
    items, _ = list_listings(
        session, vehicle_id=vehicle_id, status=ListingStatus.ACTIVE, page=1, page_size=PAGE_SIZE_MAX
    )
    data = VehicleRead.model_validate(vehicle).model_dump()
    data["listings"] = items
    return data


def vehicle_history(session: Session, vehicle_id: int) -> list[dict] | None:
    """Serie completa de snapshots (append-only) por anuncio del vehículo."""
    vehicle = session.get(Vehicle, vehicle_id)
    if vehicle is None:
        return None

    entries = []
    shown = session.scalars(
        select(Listing).where(Listing.vehicle_id == vehicle_id, price_is_possible())
    )
    for listing in sorted(shown, key=lambda l: l.first_seen_at):
        snapshots = session.scalars(
            select(ListingSnapshot)
            .where(ListingSnapshot.listing_id == listing.id)
            .order_by(ListingSnapshot.scraped_at.asc())
        ).all()
        entries.append(
            {
                "listing_id": listing.id,
                "source": listing.source,
                "source_listing_id": listing.source_listing_id,
                "url": listing.url,
                "status": listing.status,
                "snapshots": [
                    {
                        "scraped_at": s.scraped_at,
                        "price": price,
                        "currency": s.currency,
                        "mileage": s.mileage,
                    }
                    for s, price in zip(snapshots, cash_history(snapshots), strict=True)
                ],
            }
        )
    return entries


def _percentile(sorted_values: list[float], pct: int) -> float:
    """Percentil nearest-rank sobre una lista ordenada."""
    index = max(math.ceil(pct / 100 * len(sorted_values)) - 1, 0)
    return sorted_values[index]


def vehicle_market(session: Session, vehicle_id: int) -> dict | None:
    """Estadísticas del mercado del vehículo (precio del último snapshot, ACTIVE)."""
    if session.get(Vehicle, vehicle_id) is None:
        return None

    latest = latest_snapshots()
    rows = session.execute(
        select(latest.c.price, latest.c.currency)
        .join(Listing, Listing.id == latest.c.listing_id)
        .where(
            Listing.vehicle_id == vehicle_id,
            Listing.status == ListingStatus.ACTIVE,
            latest.c.price.is_not(None),
            price_is_possible(),
        )
    ).all()

    values = sorted(float(price) for price, _ in rows)
    if not values:
        return {
            "vehicle_id": vehicle_id,
            "count": 0,
            "min_price": None,
            "p10": None,
            "p50": None,
            "p90": None,
            "max_price": None,
            "mean_price": None,
            "currency": None,
        }

    currency = None
    currencies = [c for _, c in rows if c]
    if currencies:
        currency = Counter(currencies).most_common(1)[0][0]

    total = sum(values)
    return {
        "vehicle_id": vehicle_id,
        "count": len(values),
        "min_price": round(values[0], 2),
        "p10": round(_percentile(values, 10), 2),
        "p50": round(_percentile(values, 50), 2),
        "p90": round(_percentile(values, 90), 2),
        "max_price": round(values[-1], 2),
        "mean_price": round(total / len(values), 2),
        "currency": currency,
    }


def _same_brand(brand: str):
    """Cada fuente escribe la marca a su manera: «AUDI» y «Audi» son la misma."""
    return func.lower(Vehicle.brand) == brand.lower()


def list_brands(session: Session, *, q: str | None = None) -> list[str]:
    """Marcas distintas con al menos un listing ACTIVE y no histórico."""
    query = (
        select(Vehicle.brand)
        .join(Listing, Listing.vehicle_id == Vehicle.id)
        .where(
            Listing.status == ListingStatus.ACTIVE,
            Listing.is_historical.is_(False),
            price_is_possible(),
        )
        .distinct()
        .order_by(Vehicle.brand.asc())
    )
    if q:
        query = query.where(Vehicle.brand.ilike(f"%{q}%"))
    return _one_spelling(session.scalars(query))


def _one_spelling(names) -> list[str]:
    """Una sola entrada por nombre, prefiriendo la que no va toda en mayúsculas."""
    kept: dict[str, str] = {}
    for name in names:
        if kept.get(name.lower(), "").isupper() or name.lower() not in kept:
            kept[name.lower()] = name
    return [kept[key] for key in sorted(kept)]


def list_models(session: Session, *, brand: str) -> list[str]:
    """Modelos distintos para una marca con listings ACTIVE no históricos."""
    return _one_spelling(
        session.scalars(
            select(Vehicle.model)
            .join(Listing, Listing.vehicle_id == Vehicle.id)
            .where(
                _same_brand(brand),
                Listing.status == ListingStatus.ACTIVE,
                Listing.is_historical.is_(False),
                price_is_possible(),
                Vehicle.model.is_not(None),
            )
            .distinct()
            .order_by(Vehicle.model.asc())
        ).all()
    )


def list_variants(session: Session, *, brand: str, model: str) -> list[str]:
    """Versiones distintas para una marca y modelo activos."""
    return session.scalars(
        select(Vehicle.variant)
        .join(Listing, Listing.vehicle_id == Vehicle.id)
        .where(
            _same_brand(brand),
            func.lower(Vehicle.model) == model.lower(),
            Listing.status == ListingStatus.ACTIVE,
            Listing.is_historical.is_(False),
            price_is_possible(),
            Vehicle.variant.is_not(None),
            Vehicle.variant != "",
        )
        .distinct()
        .order_by(Vehicle.variant.asc())
    ).all()
