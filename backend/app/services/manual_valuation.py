"""Valorar un coche que no está entre los anuncios, metiendo sus datos a mano.

Usa el mismo motor que las oportunidades, cargando solo los comparables de su marca y
modelo.
"""

import threading
import time
from collections import Counter
from dataclasses import replace

from scrapers.base.fuel import refine_fuel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engines.offer import offer_terms
from app.engines.valuation import MarketModels, MarketRow, analyze, fetch_market_rows
from app.models import Vehicle
from app.services.normalization import normalize_identity

# Aprender un modelo cuesta memoria y algún segundo: de uno en uno y guardando el último.
_CACHE_SECONDS = 900
lock = threading.Lock()
_cached: tuple[tuple[str, str], float, MarketModels] | None = None


def market_models(session: Session, key: tuple[str, str]) -> MarketModels:
    global _cached
    if _cached and _cached[0] == key and time.monotonic() - _cached[1] < _CACHE_SECONDS:
        return _cached[2]
    _cached = None
    # Las fuentes escriben cada marca y modelo a su manera.
    pairs = []
    for brand, model in session.execute(select(Vehicle.brand, Vehicle.model).distinct()):
        identity = normalize_identity(brand=brand, model=model)
        if (identity["brand"], identity["model"]) == key:
            pairs.append((brand, model))
    models = MarketModels(fetch_market_rows(session, pairs) if pairs else [])
    _cached = key, time.monotonic(), models
    return models


def clear_cache() -> None:
    global _cached
    _cached = None


def _as_usual(row: MarketRow, pool: list[MarketRow]) -> MarketRow:
    """Lo que el usuario no sabe (generación, carrocería, motor...) se toma de lo que tiene
    la mayoría de los coches parecidos.

    El modelo cuenta un dato ausente como distinto de todos, y el error esperado se dispara.
    """
    similar = [
        other for other in pool
        if other.fuel == row.fuel and other.transmission == row.transmission and abs(other.year - row.year) <= 1
        and (not row.power_kw or not other.power_kw or 0.9 <= other.power_kw / row.power_kw <= 1.1)
    ]
    counts = Counter((name, value) for other in similar for name, value in other.specs.items() if name != "month")
    specs = {name: value for (name, value), count in counts.items() if count * 2 > len(similar)}
    return replace(row, specs=specs)


def value_car(
    session: Session,
    *,
    brand: str,
    model: str,
    year: int,
    mileage: int,
    fuel: str,
    country: str,
    transmission: str,
    power_kw: float,
    price: float | None = None,
    version: str | None = None,
    co2_g_km: float | None = None,
) -> dict:
    identity = normalize_identity(brand=brand, model=model)
    row = MarketRow(
        listing_id=0,  # no es ningún anuncio guardado
        country=country,
        price=price or 0.0,
        brand=identity["brand"] or "",
        model=identity["model"] or "",
        year=year,
        km=mileage,
        fuel=refine_fuel(fuel, version),
        transmission=transmission,
        power_kw=power_kw,
        co2_g_km=co2_g_km,
        version=version,
        # El precio que se busca es el de un profesional.
        seller_type="dealer",
    )
    with lock:
        models = market_models(session, (row.brand, row.model))
        analysis = analyze(_as_usual(row, models.pool(row.brand, row.model)), models)
    if price is None:
        # Sin precio no hay nada que comparar con el mercado.
        analysis["destinations"] = []
        analysis["warnings"] = [w for w in analysis["warnings"] if w != "suspicious_price"]
    spain = analysis["markets"].get("ES")
    return {
        "analysis": analysis,
        "offer": offer_terms(
            sale_price=spain["sale_value"] if spain else None,
            country=country,
            co2_g_km=co2_g_km,
            fuel=row.fuel,
            year=year,
        ),
    }
