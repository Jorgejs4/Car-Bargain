"""Motor de valoración: un modelo local por país y un modelo europeo.

Cada anuncio se valora por comparación con coches equivalentes, como haría un
tasador, llevando el precio de cada comparable al año, kilometraje y potencia
del coche que se valora:

- **Modelo local** (uno por país): solo comparables de ese país. Responde a
  "¿por cuánto se vende este coche allí?".
- **Modelo europeo**: comparables de todos los países, dando el mismo peso a
  cada país para que el que más anuncios tiene no domine el resultado.

De los modelos locales sale también en qué países está más barato el coche y
cuánto dejaría importarlo a cada destino.

Reglas:

- Los coches con averías o problemas graves no se valoran ni sirven de
  comparables (`has_problem`).
- Los desperfectos (texto o fotos) se descuentan como coste de reparación.
- Sin comparables suficientes no se da valor: nunca se inventa un precio.
- Los valores son precios de *anuncio*, no de venta cerrada.
"""

import logging
import math
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from statistics import median

from sqlalchemy import Text, cast, func, select, update
from sqlalchemy.orm import Session

from app.engines.import_costs import estimate_import, supported_destinations
from app.engines.repairs import RepairEstimate, estimate_repairs
from app.models import Listing, ListingSnapshot, ListingStatus, Vehicle
from app.services.deal_filters import is_clean_deal
from app.services.normalization import normalize_identity

logger = logging.getLogger(__name__)

MODEL_VERSION = "market-v1"

CONFIDENCE_HIGH = "high"
CONFIDENCE_MEDIUM = "medium"

MIN_COMPARABLES = 3
_HIGH_CONFIDENCE_COMPARABLES = 5

# Ajustados sobre la mitad de 3.546 anuncios reales (agosto de 2026) y
# comprobados sobre la otra mitad.
_YEAR_RATE = 0.07  # valor por año de diferencia
_KM_RATE_PER_10K = 0.03  # valor por cada 10.000 km de diferencia
_POWER_ELASTICITY = 0.4

# Por debajo de esto suele ser un precio de relleno ("500 €", "a consultar").
_MIN_REAL_PRICE = 800.0
# Un precio muy inferior al de mercado suele esconder un dato falso o un
# problema no contado: se muestra para revisar, no como oportunidad.
_SUSPICIOUS_RATIO = 0.45
# Con menos km un coche cuenta como nuevo a efectos de IVA intracomunitario y
# el impuesto se paga en destino: el margen calculado aquí no sería válido.
_NEW_VEHICLE_MAX_KM = 6000


@dataclass(frozen=True, slots=True)
class MarketRow:
    """Un anuncio con lo justo para valorarlo."""

    listing_id: int
    country: str
    price: float
    brand: str
    model: str
    year: int
    km: int | None = None
    fuel: str | None = None
    transmission: str | None = None
    power_kw: float | None = None
    co2_g_km: float | None = None
    has_problem: bool = False
    auction: bool = False  # el precio es una puja, no lo que costará el coche
    clean: bool = False
    repair: RepairEstimate = field(default_factory=RepairEstimate)


@dataclass(frozen=True, slots=True)
class Valuation:
    value: float
    comparables: int
    confidence: str
    countries: int = 1

    def as_dict(self) -> dict:
        return {
            "value": round(self.value, 2),
            "comparables": self.comparables,
            "confidence": self.confidence,
            "countries": self.countries,
        }


def _weighted_median(values: list[tuple[float, float]]) -> float:
    ordered = sorted(values)
    half = sum(weight for _, weight in ordered) / 2
    acc = 0.0
    for value, weight in ordered:
        acc += weight
        if acc >= half:
            return value
    return ordered[-1][0]


def _conflict(a: str | None, b: str | None) -> bool:
    """True solo si ambos datos se conocen y son distintos."""
    return bool(a and b and a != b)


def _car_key(row: MarketRow) -> tuple:
    """Identifica el coche físico: las cadenas repiten el anuncio en cada ciudad."""
    if not row.km:
        return (row.listing_id,)
    return (row.country, row.year, row.km, row.price)


def _is_comparable(row: MarketRow, other: MarketRow, *, strict: bool) -> bool:
    if other.listing_id == row.listing_id or _car_key(other) == _car_key(row):
        return False
    # Sin conocer el combustible no se compara: un híbrido enchufable sin
    # etiquetar parecía una ganga frente a los de gasolina, o al revés.
    if not row.fuel or row.fuel != other.fuel:
        return False
    if abs(other.year - row.year) > (2 if strict else 3):
        return False
    if row.power_kw and other.power_kw:
        low, high = (0.8, 1.25) if strict else (0.65, 1.55)
        return low <= other.power_kw / row.power_kw <= high
    return True


def _adjusted_price(row: MarketRow, other: MarketRow) -> float:
    """Precio del comparable llevado al año, km y potencia del coche valorado."""
    price = other.price * math.exp(_YEAR_RATE * (row.year - other.year))
    if row.km and other.km:
        diff = max(-10.0, min(10.0, (row.km - other.km) / 10_000))
        price *= math.exp(-_KM_RATE_PER_10K * diff)
    if row.power_kw and other.power_kw:
        price *= (row.power_kw / other.power_kw) ** _POWER_ELASTICITY
    return price


def _similarity(row: MarketRow, other: MarketRow) -> float:
    weight = 1 / (1 + abs(other.year - row.year))
    if row.km and other.km:
        weight /= 1 + abs(row.km - other.km) / 50_000
    if _conflict(row.transmission, other.transmission):
        weight *= 0.5
    return weight


class MarketModels:
    """Los modelos locales y el europeo, construidos sobre los mismos anuncios."""

    def __init__(self, rows: list[MarketRow]) -> None:
        self._pool: dict[tuple[str, str], list[MarketRow]] = defaultdict(list)
        seen: set[tuple] = set()
        for row in rows:
            if row.has_problem or row.auction or row.price < _MIN_REAL_PRICE or not row.year:
                continue
            key = (row.brand, row.model, *_car_key(row))
            if key not in seen:
                seen.add(key)
                self._pool[row.brand, row.model].append(row)

    def _value(self, row: MarketRow, pool: list[MarketRow], *, per_country: bool) -> Valuation | None:
        if not row.year:
            return None
        for strict in (True, False):
            comps = [other for other in pool if _is_comparable(row, other, strict=strict)]
            if len(comps) < MIN_COMPARABLES:
                continue
            by_country = Counter(other.country for other in comps)
            value = _weighted_median(
                [
                    (
                        _adjusted_price(row, other),
                        _similarity(row, other) / (by_country[other.country] if per_country else 1),
                    )
                    for other in comps
                ]
            )
            high = strict and len(comps) >= _HIGH_CONFIDENCE_COMPARABLES
            return Valuation(
                value=value,
                comparables=len(comps),
                confidence=CONFIDENCE_HIGH if high else CONFIDENCE_MEDIUM,
                countries=len(by_country),
            )
        return None

    def local(self, row: MarketRow) -> dict[str, Valuation]:
        """Valor del coche en cada país que tenga comparables suficientes."""
        by_country: dict[str, list[MarketRow]] = defaultdict(list)
        for other in self._pool.get((row.brand, row.model), []):
            by_country[other.country].append(other)
        values = {
            country: self._value(row, pool, per_country=False) for country, pool in by_country.items()
        }
        return {country: value for country, value in values.items() if value is not None}

    def european(self, row: MarketRow) -> Valuation | None:
        """Valor europeo; exige al menos dos países para no ser un modelo local."""
        value = self._value(row, self._pool.get((row.brand, row.model), []), per_country=True)
        return value if value is not None and value.countries >= 2 else None


def analyze(row: MarketRow, models: MarketModels) -> dict:
    """Análisis completo de un anuncio, listo para guardar como JSON."""
    analysis: dict = {
        "version": MODEL_VERSION,
        "excluded": "problem" if row.has_problem else None,
        "markets": {},
        "europe": None,
        "cheapest": [],
        "own_value": None,
        "own_basis": None,
        "repair": row.repair.as_dict(),
        "destinations": [],
        "warnings": [],
    }
    if row.has_problem:
        return analysis

    markets = models.local(row)
    europe = models.european(row)
    analysis["markets"] = {country: value.as_dict() for country, value in sorted(markets.items())}
    analysis["europe"] = europe.as_dict() if europe else None
    analysis["cheapest"] = sorted(markets, key=lambda country: markets[country].value)

    own = markets.get(row.country) or europe
    if own is not None:
        analysis["own_value"] = round(max(own.value - row.repair.cost, 0.0), 2)
        analysis["own_basis"] = "local" if row.country in markets else "europe"

    reference = own or next(iter(markets.values()), None)
    if row.price < _MIN_REAL_PRICE or (
        reference is not None and row.price < reference.value * _SUSPICIOUS_RATIO
    ):
        analysis["warnings"].append("suspicious_price")
    if row.auction:
        analysis["warnings"].append("auction")
    if row.km is not None and row.km <= _NEW_VEHICLE_MAX_KM:
        analysis["warnings"].append("new_vehicle_vat")
    if row.country != "ES" and row.co2_g_km is None and row.fuel != "electric":
        analysis["warnings"].append("unknown_co2")

    for country, market in markets.items():
        if country == row.country:
            continue
        sale_value = market.value - row.repair.cost
        destination = {
            "country": country,
            "sale_value": round(sale_value, 2),
            "comparables": market.comparables,
            "confidence": market.confidence,
            "costs_known": country in supported_destinations(),
            "import_cost": None,
            "total_cost": None,
            "margin": None,
            "roi": None,
        }
        if destination["costs_known"]:
            estimate = estimate_import(
                source_country=row.country,
                target_country=country,
                price_eur=row.price,
                co2_g_km=row.co2_g_km,
                fuel=row.fuel,
            )
            total = row.price + estimate.total_import_cost
            destination.update(
                import_cost=estimate.total_import_cost,
                total_cost=round(total, 2),
                margin=round(sale_value - total, 2),
                roi=round((sale_value - total) / total, 4),
            )
        analysis["destinations"].append(destination)
    # Primero los destinos con margen calculado, de mejor a peor.
    analysis["destinations"].sort(
        key=lambda d: (d["margin"] is None, -(d["margin"] or 0), -d["sale_value"])
    )
    return analysis


# "Subasta" en los idiomas de los portales (expresión regular de PostgreSQL).
_AUCTION_PATTERN = r"\m(auction|veiling|subasta|asta|ench[eè]res?|versteigerung|auktion)\M"
_OWN_FIELDS = ("year", "fuel", "transmission", "power_kw", "co2_g_km")


def fetch_market_rows(session: Session) -> list[MarketRow]:
    """Anuncios vivos con su último precio, en una sola consulta.

    Solo pide las columnas que usa el modelo. La versión anterior descargaba
    dos registros completos (con su JSON) por anuncio en cada ejecución.
    """
    raw = ListingSnapshot.raw_data
    latest = (
        select(
            ListingSnapshot.listing_id,
            ListingSnapshot.price,
            ListingSnapshot.mileage,
            ListingSnapshot.title.op("~*")(_AUCTION_PATTERN).label("auction"),
            *(raw[name].astext.label(name) for name in _OWN_FIELDS),
        )
        .distinct(ListingSnapshot.listing_id)
        .order_by(
            ListingSnapshot.listing_id,
            ListingSnapshot.scraped_at.desc(),
            ListingSnapshot.id.desc(),
        )
        .subquery()
    )
    text = Listing.text_signals
    query = (
        select(
            Listing.id,
            Listing.country,
            Listing.needs_review,
            Listing.photo_signals,
            text["has_problem"].astext.label("has_problem"),
            text["deal_eligible"].astext.label("deal_eligible"),
            text["cosmetic_types"].label("cosmetic_types"),
            latest.c.price,
            latest.c.mileage,
            latest.c.auction,
            Vehicle.brand,
            Vehicle.model,
            # Los datos del propio anuncio mandan: el vehículo emparejado puede
            # ser de un año más o menos.
            *(
                func.coalesce(latest.c[name], cast(getattr(Vehicle, name), Text)).label(name)
                for name in _OWN_FIELDS
            ),
        )
        .join(latest, latest.c.listing_id == Listing.id)
        .join(Vehicle, Vehicle.id == Listing.vehicle_id)
        .where(
            Listing.status.in_([ListingStatus.ACTIVE, ListingStatus.STALE]),
            Listing.is_historical.is_(False),
            latest.c.price.is_not(None),
        )
    )
    rows = []
    for r in session.execute(query):
        identity = normalize_identity(brand=r.brand, model=r.model)
        rows.append(
            MarketRow(
                listing_id=r.id,
                country=(r.country or "").upper(),
                price=float(r.price),
                brand=identity["brand"] or "",
                model=identity["model"] or "",
                year=int(r.year or 0),
                km=r.mileage,
                fuel=r.fuel,
                transmission=r.transmission,
                power_kw=float(r.power_kw) if r.power_kw else None,
                co2_g_km=float(r.co2_g_km) if r.co2_g_km else None,
                has_problem=r.has_problem == "true",
                auction=bool(r.auction),
                clean=is_clean_deal(
                    {"deal_eligible": r.deal_eligible == "true"}, r.photo_signals, r.needs_review
                ),
                repair=estimate_repairs(r.cosmetic_types, r.photo_signals),
            )
        )
    return rows


def _listing_values(row: MarketRow, analysis: dict) -> dict:
    """Columnas de `listings` derivadas del análisis (las usan filtros y orden)."""
    own = analysis["own_value"]
    trusted = not {"suspicious_price", "auction"} & set(analysis["warnings"])
    spain = analysis["markets"].get("ES")
    to_spain = next((d for d in analysis["destinations"] if d["country"] == "ES"), None)

    import_cost = total_cost = None
    if row.country != "ES" and not row.has_problem:
        estimate = estimate_import(
            source_country=row.country,
            target_country="ES",
            price_eur=row.price,
            co2_g_km=row.co2_g_km,
            fuel=row.fuel,
        )
        import_cost = estimate.total_import_cost
        total_cost = round(row.price + import_cost, 2)

    margin = score = None
    publishable = row.clean and trusted and "new_vehicle_vat" not in analysis["warnings"]
    if to_spain is not None and publishable:
        margin = to_spain["margin"]
        score = round(margin / to_spain["sale_value"], 6) if to_spain["sale_value"] > 0 else None

    has_own = bool(own) and trusted
    return {
        "id": row.listing_id,
        "predicted_price": own,
        "absolute_margin": round(own - row.price, 2) if has_own else None,
        "bargain_score": round((own - row.price) / own, 6) if has_own else None,
        "predicted_price_es": (
            round(max(spain["value"] - row.repair.cost, 0.0), 2) if spain else None
        ),
        "estimated_import_cost": import_cost,
        "total_cost_es": total_cost,
        "cross_border_margin": margin,
        "cross_border_score": score,
        "market_analysis": analysis,
    }


def score_all(session: Session) -> dict:
    """Valora todos los anuncios vivos. El commit lo decide el llamador."""
    started = time.monotonic()
    rows = fetch_market_rows(session)
    models = MarketModels(rows)

    values: list[dict] = []
    errors: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        analysis = analyze(row, models)
        values.append(_listing_values(row, analysis))
        # Cada coche se predice sin usar su propio anuncio: el error es honesto.
        local = analysis["markets"].get(row.country)
        if local and row.price >= _MIN_REAL_PRICE:
            errors[row.country].append(abs(local["value"] - row.price) / row.price)
        if analysis["europe"] and row.price >= _MIN_REAL_PRICE:
            errors["EUROPE"].append(abs(analysis["europe"]["value"] - row.price) / row.price)

    if values:
        session.execute(update(Listing), values)
        session.expire_all()

    result = {
        "trained": bool(rows),
        "listings": len(rows),
        "scored": sum(v["predicted_price"] is not None for v in values),
        "excluded": sum(row.has_problem for row in rows),
        "opportunities": sum((v["cross_border_margin"] or 0) > 0 for v in values),
        "median_error": {
            market: {"error": round(median(errs), 4), "n": len(errs)}
            for market, errs in sorted(errors.items())
        },
        "version": MODEL_VERSION,
        "duration_ms": int((time.monotonic() - started) * 1000),
    }
    logger.info("score_all: %s", result)
    return result
