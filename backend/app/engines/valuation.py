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
- La nota de las fotos (`photo_value.py`) ajusta el precio de los comparables igual
  que el año o los kilómetros. Sin nota en alguno de los dos coches, no se ajusta.
- Pesan más los comparables cuya versión se escribe parecida: así un acabado básico
  no se valora con los caros, ni una generación con la siguiente.
- Los desperfectos del texto se descuentan como coste de reparación.
- Sin comparables suficientes no se da valor: nunca se inventa un precio.
- Los valores son precios de *anuncio*, no de venta cerrada.
"""

import logging
import math
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from statistics import median

from scrapers.base.fuel import refine_fuel
from sqlalchemy import Text, case, cast, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.engines.import_costs import (
    ImportEstimate,
    estimate_import,
    rules_outdated,
    supported_destinations,
)
from app.engines.repairs import RepairEstimate, estimate_repairs
from app.engines.resale_costs import estimate_resale
from app.models import Listing, ListingSnapshot, ListingStatus, Vehicle
from app.services.deal_filters import is_clean_deal
from app.services.normalization import normalize_identity
from app.services.photo_value import PHOTO_VALUE_VERSION

logger = logging.getLogger(__name__)

MODEL_VERSION = "market-v7"

CONFIDENCE_HIGH = "high"
CONFIDENCE_MEDIUM = "medium"

MIN_COMPARABLES = 3
# Un anuncio deja de servir de comparable cuando lleva este tiempo sin verse. En
# diciembre de 2026, valorar en España solo con los de agosto (casi todos de coches.net)
# daba un 9 % de más. El plazo es prudencial: aún no hay datos para afinarlo.
MAX_COMPARABLE_AGE = timedelta(days=90)
# Cada análisis es un JSON largo: se guardan por bloques para que la memoria no
# dependa de cuántos anuncios haya.
_SAVE_BLOCK = 500
_HIGH_CONFIDENCE_COMPARABLES = 5
# Para hablar de margen hace falta más. Con menos de 8 comparables, el margen
# anunciado era casi el doble del real; y al elegir los coches con más margen se
# eligen también los más sobrevalorados. Vender al precio que mejora a dos
# tercios de la competencia lo corrige: medido en diciembre de 2026 con 386
# Audi A3 españoles, el margen calculado así coincide con el real.
MIN_SALE_COMPARABLES = 8
_SALE_QUANTILE = 1 / 3
# Y que se pueda uno fiar de ellos: varios muy parecidos (año y potencia) y precios que
# no discrepen. La mitad central, ya ajustada, no puede ocupar más de un 25 % del valor.
_MIN_CLOSE_FOR_SALE = 4
_MAX_SALE_SPREAD = 0.25

# Ajustados sobre la mitad de 3.546 anuncios reales (agosto de 2026) y
# comprobados sobre la otra mitad.
_YEAR_RATE = 0.07  # valor por año de diferencia
_KM_RATE_PER_10K = 0.03  # valor por cada 10.000 km de diferencia
_POWER_ELASTICITY = 0.4
# Cuánto más pesa un comparable cuya versión se escribe igual (e^2, unas 7 veces) que
# otro sin nada en común. Ajustado con cinco modelos y comprobado con otros cinco.
_VERSION_WEIGHT = 2.0
# Tope del ajuste por fotos: unas fotos raras no pueden cambiar el valor sin límite.
_MAX_PHOTO_ADJUSTMENT = 0.25
_MIN_PHOTO_REFERENCES = 8

# Por debajo de esto suele ser un precio de relleno ("500 €", "a consultar").
_MIN_REAL_PRICE = 800.0
# Un precio muy inferior al de mercado suele esconder un dato falso o un
# problema no contado: se muestra para revisar, no como oportunidad.
_SUSPICIOUS_RATIO = 0.45
# Y uno muchas veces mayor que el del modelo es de relleno ("999.999 €"): no es comparable.
_MAX_PRICE_RATIO = 10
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
    weight_kg: float | None = None
    has_problem: bool = False
    auction: bool = False  # el precio es una puja, no lo que costará el coche
    clean: bool = False
    repair: RepairEstimate = field(default_factory=RepairEstimate)
    active: bool = True
    photo_value: float | None = None  # nota de las fotos, en logaritmo del precio
    financed_price: float | None = None  # el publicado, si `price` es el de contado
    version: str | None = None  # como la escribe el anuncio: "S line 35 TDI"

    @property
    def listed_price(self) -> float:
        return self.financed_price or self.price


@dataclass(frozen=True, slots=True)
class Valuation:
    value: float
    comparables: int
    confidence: str
    countries: int = 1
    sale_value: float | None = None  # precio para competir; None si no es fiable

    def as_dict(self) -> dict:
        return {
            "sale_value": round(self.sale_value, 2) if self.sale_value is not None else None,
            "value": round(self.value, 2),
            "comparables": self.comparables,
            "confidence": self.confidence,
            "countries": self.countries,
        }


def _weighted_quantile(values: list[tuple[float, float]], quantile: float = 0.5) -> float:
    ordered = sorted(values)
    target = sum(weight for _, weight in ordered) * quantile
    acc = 0.0
    for value, weight in ordered:
        acc += weight
        if acc >= target:
            return value
    return ordered[-1][0]


def _conflict(a: str | None, b: str | None) -> bool:
    """True solo si ambos datos se conocen y son distintos."""
    return bool(a and b and a != b)


# Las cadenas (Flexicar, Autohero, OcasionPlus...) anuncian cada coche en todas
# sus ciudades: en diciembre de 2026 eran la mitad de los Audi A3 de España.
_SAME_CAR_PRICE_GAP = 0.10
_MIN_CROSS_COUNTRY_KM = 1000
# Por debajo está a estrenar: los kilómetros no distinguen un coche de otro.
_MIN_USED_KM = 100


def _used_km(row: MarketRow) -> int | None:
    return row.km if row.km and row.km >= _MIN_USED_KM else None


def _same_car(a: MarketRow, b: MarketRow) -> bool:
    """¿Son dos anuncios del mismo coche físico? (misma marca y modelo)

    Se comparan los precios publicados: el de contado puede no haberse leído en uno.
    """
    if a.year != b.year or _conflict(a.fuel, b.fuel):
        return False
    if _used_km(a) is None and _used_km(b) is None:
        # Unidades iguales a estrenar: para el mercado son una sola oferta.
        return bool(a.version) and (a.country, a.listed_price, a.version, a.power_kw) == (
            b.country,
            b.listed_price,
            b.version,
            b.power_kw,
        )
    if a.km != b.km:
        return False
    if a.country != b.country:
        # Un vendedor que publica en varios países pone el mismo precio en todos. Con
        # pocos kilómetros coinciden coches distintos de un mismo lote.
        same_power = not (a.power_kw and b.power_kw) or abs(a.power_kw - b.power_kw) <= 1
        return a.listed_price == b.listed_price and same_power and a.km >= _MIN_CROSS_COUNTRY_KM and a.km % 1000 != 0
    if a.km % 1000 == 0:  # kilómetros redondos: coinciden por casualidad
        return a.listed_price == b.listed_price
    return abs(a.listed_price - b.listed_price) <= _SAME_CAR_PRICE_GAP * max(
        a.listed_price, b.listed_price
    )


def _shown_first(row: MarketRow) -> tuple:
    return (
        not row.active,
        row.listed_price,
        row.financed_price is None,
        row.country != "ES",
        row.listing_id,
    )


def find_duplicates(rows: list[MarketRow]) -> dict[int, int]:
    """Anuncio repetido -> el que representa al coche: activo, más barato y, a igual
    precio, el que ya tiene leído el de contado y luego el de España, sin importación."""
    groups: dict[tuple, list[MarketRow]] = defaultdict(list)
    for row in rows:
        groups[row.brand, row.model, row.year, _used_km(row)].append(row)
    duplicates: dict[int, int] = {}
    for group in groups.values():
        shown: list[MarketRow] = []
        for row in sorted(group, key=_shown_first):
            same = next((other for other in shown if _same_car(row, other)), None)
            if same is None:
                shown.append(row)
            else:
                duplicates[row.listing_id] = same.listing_id
    return duplicates


def _is_comparable(row: MarketRow, other: MarketRow, *, strict: bool) -> bool:
    if other.listing_id == row.listing_id or _same_car(row, other):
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
    if row.photo_value is not None and other.photo_value is not None:
        price *= math.exp(_photo_adjustment(row.photo_value - other.photo_value))
    return price


def _photo_adjustment(difference: float) -> float:
    return max(-_MAX_PHOTO_ADJUSTMENT, min(_MAX_PHOTO_ADJUSTMENT, difference))


def _similarity(row: MarketRow, other: MarketRow) -> float:
    weight = 1 / (1 + abs(other.year - row.year))
    if row.km and other.km:
        weight /= 1 + abs(row.km - other.km) / 50_000
    if _conflict(row.transmission, other.transmission):
        weight *= 0.5
    return weight


class _VersionWeights:
    """Parecido entre versiones según las palabras que comparten.

    Las raras dicen más que las comunes: en un Audi Q5, "e-hybrid" separa generaciones
    y "quattro" no. No hay listas de acabados: sale de los propios anuncios.
    """

    def __init__(self, pool: list[MarketRow]) -> None:
        self._words = {row.listing_id: _version_words(row) for row in pool}
        self._counts = Counter(word for words in self._words.values() for word in words)
        self._size = len(pool)

    def _rarity(self, words: frozenset[str]) -> float:
        return sum(math.log((self._size + 1) / (self._counts[word] + 0.5)) for word in words)

    def __call__(self, row: MarketRow, others: list[MarketRow]) -> list[float]:
        mine = self._words.get(row.listing_id) or _version_words(row)
        weights = []
        for other in others:
            theirs = self._words[other.listing_id]
            total = self._rarity(mine | theirs)
            shared = self._rarity(mine & theirs) / total if total > 0 else 0.0
            weights.append(math.exp(_VERSION_WEIGHT * shared))
        return weights


def _version_words(row: MarketRow) -> frozenset[str]:
    words = re.findall(r"[^\W_]+", (row.version or "").lower())
    return frozenset(word for word in words if len(word) > 1 or word.isdigit())


class MarketModels:
    """Los modelos locales y el europeo, construidos sobre los mismos anuncios."""

    def __init__(self, rows: list[MarketRow]) -> None:
        self._pool: dict[tuple[str, str], list[MarketRow]] = defaultdict(list)
        self.duplicates = find_duplicates(rows)
        for row in rows:
            if row.has_problem or row.auction or row.price < _MIN_REAL_PRICE or not row.year:
                continue
            if row.listing_id not in self.duplicates:
                self._pool[row.brand, row.model].append(row)

        for key, pool in self._pool.items():
            limit = median(row.price for row in pool) * _MAX_PRICE_RATIO
            self._pool[key] = [row for row in pool if row.price <= limit]

        self._version_weights = {key: _VersionWeights(pool) for key, pool in self._pool.items()}
        self._photo_reference = {
            key: median(notes)
            for key, pool in self._pool.items()
            if len(notes := [r.photo_value for r in pool if r.photo_value is not None])
            >= _MIN_PHOTO_REFERENCES
        }

    def photo_effect(self, row: MarketRow) -> float | None:
        """Cuánto suben o bajan las fotos el valor frente a la mediana de su modelo."""
        reference = self._photo_reference.get((row.brand, row.model))
        if row.photo_value is None or reference is None:
            return None
        return round(math.exp(_photo_adjustment(row.photo_value - reference)) - 1, 4)

    def _value(self, row: MarketRow, pool: list[MarketRow], *, per_country: bool) -> Valuation | None:
        if not row.year:
            return None
        close = [other for other in pool if _is_comparable(row, other, strict=True)]
        wide = close
        if len(close) < MIN_SALE_COMPARABLES:
            wide = [other for other in pool if _is_comparable(row, other, strict=False)]
        # Mejor pocos coches muy parecidos que unos pocos más algo distintos,
        # salvo que con estos se llegue a los necesarios para hablar de venta.
        use_wide = len(wide) >= MIN_SALE_COMPARABLES or len(close) < MIN_COMPARABLES
        strict, comps = (wide is close, wide) if use_wide else (True, close)
        if len(comps) >= MIN_COMPARABLES:
            by_country = Counter(other.country for other in comps)
            version_weights = self._version_weights[row.brand, row.model](row, comps)
            prices = [
                (
                    _adjusted_price(row, other),
                    _similarity(row, other)
                    * version_weight
                    / (by_country[other.country] if per_country else 1),
                )
                for other, version_weight in zip(comps, version_weights, strict=True)
            ]
            high = strict and len(comps) >= _HIGH_CONFIDENCE_COMPARABLES
            value = _weighted_quantile(prices)
            spread = _weighted_quantile(prices, 0.75) - _weighted_quantile(prices, 0.25)
            can_sell = (
                len(comps) >= MIN_SALE_COMPARABLES
                and len(close) >= _MIN_CLOSE_FOR_SALE
                and spread <= _MAX_SALE_SPREAD * value
            )
            return Valuation(
                value=value,
                comparables=len(comps),
                confidence=CONFIDENCE_HIGH if high else CONFIDENCE_MEDIUM,
                countries=len(by_country),
                sale_value=_weighted_quantile(prices, _SALE_QUANTILE) if can_sell else None,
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


def _import_estimate(row: MarketRow, target: str) -> ImportEstimate | None:
    return estimate_import(
        source_country=row.country,
        target_country=target,
        price_eur=row.price,
        co2_g_km=row.co2_g_km,
        fuel=row.fuel,
        year=row.year or None,
        power_kw=row.power_kw,
        weight_kg=row.weight_kg,
    )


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
        "resale_costs": None,
        "warnings": [],
        "photo_effect": models.photo_effect(row),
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
        reference is not None
        and not _SUSPICIOUS_RATIO <= row.price / reference.value <= _MAX_PRICE_RATIO
    ):
        analysis["warnings"].append("suspicious_price")
    if row.auction:
        analysis["warnings"].append("auction")
    if row.km is not None and row.km <= _NEW_VEHICLE_MAX_KM:
        analysis["warnings"].append("new_vehicle_vat")
    if row.country != "ES" and row.co2_g_km is None and row.fuel != "electric":
        analysis["warnings"].append("unknown_co2")
    if rules_outdated():
        analysis["warnings"].append("old_tax_rules")

    for country, market in markets.items():
        if country == row.country or market.sale_value is None:
            continue
        sale_value = market.sale_value - row.repair.cost
        estimate = _import_estimate(row, country) if country in supported_destinations() else None
        destination = {
            "country": country,
            "sale_value": round(sale_value, 2),
            "comparables": market.comparables,
            "confidence": market.confidence,
            "costs_known": estimate is not None,
            "import_cost": None,
            "total_cost": None,
            "margin": None,
            "roi": None,
        }
        if estimate is not None:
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

    Solo pide los datos que usa el modelo: el plan gratuito de Neon limita el tráfico.
    """
    raw = ListingSnapshot.raw_data
    latest = (
        select(
            ListingSnapshot.listing_id,
            ListingSnapshot.price,
            ListingSnapshot.mileage,
            ListingSnapshot.title.op("~*")(_AUCTION_PATTERN).label("auction"),
            func.coalesce(raw["variant"].astext, ListingSnapshot.title).label("version"),
            *(raw[name].astext.label(name) for name in (*_OWN_FIELDS, "weight_kg", "financed_price")),
        )
        .distinct(ListingSnapshot.listing_id)
        .order_by(
            ListingSnapshot.listing_id,
            ListingSnapshot.scraped_at.desc(),
            ListingSnapshot.id.desc(),
        )
        .subquery()
    )
    text, photos = Listing.text_signals, Listing.photo_signals
    oldest = datetime.now(timezone.utc) - MAX_COMPARABLE_AGE
    query = (
        select(
            Listing.id,
            Listing.country,
            Listing.status,
            Listing.needs_review,
            photos["has_visible_damage"].astext.label("damage"),
            # Solo valen notas de la versión actual: las de otra no son comparables.
            case((photos["value_version"].astext == PHOTO_VALUE_VERSION, photos["value"].astext)).label(
                "photo_value"
            ),
            text["has_problem"].astext.label("has_problem"),
            text["deal_eligible"].astext.label("deal_eligible"),
            text["cosmetic_types"].label("cosmetic_types"),
            latest.c.price,
            latest.c.mileage,
            latest.c.auction,
            latest.c.weight_kg,
            latest.c.financed_price,
            latest.c.version,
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
            or_(Listing.last_seen_at.is_(None), Listing.last_seen_at >= oldest),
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
                fuel=refine_fuel(r.fuel, r.version),
                transmission=r.transmission,
                power_kw=float(r.power_kw) if r.power_kw else None,
                co2_g_km=float(r.co2_g_km) if r.co2_g_km else None,
                weight_kg=float(r.weight_kg) if r.weight_kg else None,
                has_problem=r.has_problem == "true",
                auction=bool(r.auction),
                clean=is_clean_deal(
                    {"deal_eligible": r.deal_eligible == "true"},
                    {"has_visible_damage": r.damage == "true"},
                    r.needs_review,
                ),
                repair=estimate_repairs(r.cosmetic_types),
                active=r.status == ListingStatus.ACTIVE,
                photo_value=float(r.photo_value) if r.photo_value else None,
                financed_price=float(r.financed_price) if r.financed_price else None,
                version=r.version,
            )
        )
    return rows


def _listing_values(row: MarketRow, analysis: dict) -> dict:
    """Columnas de `listings` derivadas del análisis (las usan filtros y orden)."""
    own = analysis["own_value"]
    trusted = not {"suspicious_price", "auction"} & set(analysis["warnings"])
    sale = analysis["markets"].get("ES", {}).get("sale_value")
    if sale is not None:
        sale = round(max(sale - row.repair.cost, 0.0), 2)

    import_cost = total_cost = None
    if row.country != "ES" and not row.has_problem:
        import_cost = _import_estimate(row, "ES").total_import_cost  # España siempre se calcula
        total_cost = round(row.price + import_cost, 2)

    margin = net_margin = score = None
    # El IVA de un coche casi nuevo solo se paga al importarlo.
    vat_risk = row.country != "ES" and "new_vehicle_vat" in analysis["warnings"]
    if sale and row.clean and trusted and not vat_risk:
        margin = round(sale - (row.price if total_cost is None else total_cost), 2)
        score = round(margin / sale, 6)
        resale = estimate_resale(sale_price=sale, purchase_price=row.price)
        net_margin = round(margin - resale.total, 2)
        analysis["resale_costs"] = resale.as_dict()

    has_own = bool(own) and trusted
    return {
        "id": row.listing_id,
        "predicted_price": own,
        "absolute_margin": round(own - row.price, 2) if has_own else None,
        "bargain_score": round((own - row.price) / own, 6) if has_own else None,
        "predicted_price_es": sale,
        "estimated_import_cost": import_cost,
        "total_cost_es": total_cost,
        "cross_border_margin": margin,
        "cross_border_score": score,
        "net_margin": net_margin,
        "market_analysis": analysis,
    }


def score_all(session: Session) -> dict:
    """Valora todos los anuncios vivos. El commit lo decide el llamador."""
    started = time.monotonic()
    rows = fetch_market_rows(session)
    models = MarketModels(rows)

    scored = opportunities = 0
    block: list[dict] = []
    errors: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        analysis = analyze(row, models)
        values = _listing_values(row, analysis)
        scored += values["predicted_price"] is not None
        net_margin = values["net_margin"]
        opportunities += net_margin is not None and net_margin >= settings.min_net_margin
        block.append(values | {"duplicate_of_id": models.duplicates.get(row.listing_id)})
        if len(block) == _SAVE_BLOCK:
            session.execute(update(Listing), block)
            block = []
        # Cada coche se predice sin usar su propio anuncio: el error es honesto.
        local = analysis["markets"].get(row.country)
        if local and row.price >= _MIN_REAL_PRICE:
            errors[row.country].append(abs(local["value"] - row.price) / row.price)
        if analysis["europe"] and row.price >= _MIN_REAL_PRICE:
            errors["EUROPE"].append(abs(analysis["europe"]["value"] - row.price) / row.price)

    if block:
        session.execute(update(Listing), block)
    session.expire_all()

    result = {
        "trained": bool(rows),
        "listings": len(rows),
        "scored": scored,
        "excluded": sum(row.has_problem for row in rows),
        "duplicates": len(models.duplicates),
        "opportunities": opportunities,
        "median_error": {
            market: {"error": round(median(errs), 4), "n": len(errs)}
            for market, errs in sorted(errors.items())
        },
        "version": MODEL_VERSION,
        "duration_ms": int((time.monotonic() - started) * 1000),
    }
    logger.info("score_all: %s", result)
    return result
