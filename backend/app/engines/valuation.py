"""Motor de valoración: un modelo local por país y un modelo europeo.

Con 30 anuncios o más del mismo modelo, su precio se aprende de todos ellos a la vez
(`price_model.py`). Con menos, cada anuncio se compara con los equivalentes, como haría
un tasador, llevando el precio de cada comparable al año, kilometraje y potencia del
coche que se valora:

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
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from statistics import median

import numpy as np
from scrapers.base.fuel import refine_fuel
from sqlalchemy import Text, case, cast, func, or_, select, tuple_, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.engines.import_costs import (
    ImportEstimate,
    estimate_import,
    rules_outdated,
    supported_destinations,
)
from app.engines.price_model import MIN_CARS, Estimate, PriceModel, version_words
from app.engines.repairs import RepairEstimate, estimate_repairs
from app.engines.resale_costs import (
    BUYERS,
    TRANSFER_TAX,
    estimate_resale,
    transfer_tax_rate,
)
from app.models import Listing, ListingSnapshot, ListingStatus, Vehicle
from app.services.deal_filters import is_clean_deal
from app.services.normalization import normalize_identity
from app.services.photo_value import PHOTO_VALUE_VERSION

logger = logging.getLogger(__name__)

MODEL_VERSION = "market-v13"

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
# eligen también los más sobrevalorados. Por eso se vende al precio que mejora
# a cuatro quintos de la competencia.
MIN_SALE_COMPARABLES = 8
_SALE_QUANTILE = 1 / 5
# Y que se pueda uno fiar de ellos: varios muy parecidos (año y potencia) y precios que
# no discrepen. La mitad central, ya ajustada, no puede ocupar más de un 25 % del valor.
_MIN_CLOSE_FOR_SALE = 4
_MAX_SALE_SPREAD = 0.25
# Con el precio aprendido de todo el modelo se sabe el error esperado (`Estimate.sd`): hasta
# dónde se enseña un valor, se da por fiable y se calcula un margen con él.
_MAX_SD = 0.17
_HIGH_CONFIDENCE_SD = 0.09
# El de la venta se midió ocultando anuncios: del 11 % al 13 % casi no se pierde más (la venta
# ya descuenta ese error entero); a partir del 13 % las pérdidas se doblan.
_MAX_SALE_SD = 0.13
# La venta descuenta un error esperado entero: 4 de cada 5 anuncios piden más. Con menos
# descuento, demasiadas oportunidades perdían dinero (medido en docs/MODELOS_DE_MERCADO.md).
_SALE_SDS = 1.0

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
# Un precio muy inferior al de mercado suele esconder un golpe, kilómetros falsos o una
# estafa: se muestra para revisar, no como oportunidad. Medido en docs/MODELOS_DE_MERCADO.md.
_SUSPICIOUS_RATIO = 0.65
# Y uno muchas veces mayor que el del modelo es de relleno ("999.999 €"): no es comparable.
_MAX_PRICE_RATIO = 10
# Con menos anuncios, la mediana no basta para llamar imposible a un precio.
_MIN_PRICE_REFERENCES = 8
IMPOSSIBLE_PRICE = "impossible_price"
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
    seller_type: str | None = None
    specs: dict[str, int] = field(default_factory=dict)  # `NormalizedListing.specs`
    seller_fees: float = 0.0  # gastos que el vendedor cobra aparte del precio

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


def _medians(rows: list[MarketRow], key) -> dict:
    """Precio mediano de cada grupo con anuncios suficientes."""
    prices: dict = defaultdict(list)
    for row in rows:
        if row.year and row.price >= _MIN_REAL_PRICE and not (row.has_problem or row.auction):
            prices[key(row)].append(row.price)
    return {k: median(v) for k, v in prices.items() if len(v) >= _MIN_PRICE_REFERENCES}


def find_impossible_prices(rows: list[MarketRow]) -> set[int]:
    """Precios que no pueden ser el de venta: de relleno ("999.999 €") o una cuota.

    Por arriba se compara con el modelo entero. Por abajo, solo con los de su mismo año:
    un coche viejo vale una fracción de su modelo sin que el precio sea falso.
    """
    models = _medians(rows, lambda row: (row.brand, row.model))
    years = _medians(rows, lambda row: (row.brand, row.model, row.year))
    impossible = set()
    for row in rows:
        model = models.get((row.brand, row.model))
        year = years.get((row.brand, row.model, row.year))
        too_high = model is not None and row.price > model * _MAX_PRICE_RATIO
        # Una puja o un coche averiado sí pueden costar muy poco.
        too_low = (
            year is not None
            and row.price * _MAX_PRICE_RATIO < year
            and not (row.has_problem or row.auction)
        )
        if too_high or too_low:
            impossible.add(row.listing_id)
    return impossible


def _is_comparable(row: MarketRow, other: MarketRow, *, strict: bool) -> bool:
    if other.listing_id == row.listing_id or _same_car(row, other):
        return False
    return _is_similar(row, other, strict=strict)


def _is_similar(row: MarketRow, other: MarketRow, *, strict: bool) -> bool:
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
    if row.km is not None and other.km is not None:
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
    if row.km is not None and other.km is not None:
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
        self._words = {row.listing_id: version_words(row.version) for row in pool}
        self._counts = Counter(word for words in self._words.values() for word in words)
        self._size = len(pool)

    def _rarity(self, words: frozenset[str]) -> float:
        return sum(math.log((self._size + 1) / (self._counts[word] + 0.5)) for word in words)

    def __call__(self, row: MarketRow, others: list[MarketRow]) -> list[float]:
        mine = self._words.get(row.listing_id) or version_words(row.version)
        weights = []
        for other in others:
            theirs = self._words[other.listing_id]
            total = self._rarity(mine | theirs)
            shared = self._rarity(mine & theirs) / total if total > 0 else 0.0
            weights.append(math.exp(_VERSION_WEIGHT * shared))
        return weights


def _count_comparables(rows: list[MarketRow], pool: list[MarketRow]) -> list[Counter]:
    """Por cada coche, cuántos comparables tiene en cada país (`_is_comparable`, en bloque)."""
    fuels = {fuel: i for i, fuel in enumerate({row.fuel for row in pool if row.fuel})}
    countries = sorted({row.country for row in pool})
    pool_fuel = np.array([fuels.get(row.fuel, -1) for row in pool])
    pool_year = np.array([row.year for row in pool])
    pool_power = np.array([row.power_kw or np.nan for row in pool], float)
    in_country = np.array([[row.country == country for country in countries] for row in pool])
    counts = []
    for row in rows:
        ratio = pool_power / (row.power_kw or np.nan)
        similar = (
            (pool_fuel == fuels.get(row.fuel, -2))
            & (np.abs(pool_year - row.year) <= 3)
            & (np.isnan(ratio) | ((ratio >= 0.65) & (ratio <= 1.55)))
        )
        counts.append(Counter(dict(zip(countries, map(int, in_country[similar].sum(0)), strict=True))))
    return counts


class _LearnedPrices:
    """Los valores de todos los coches de un modelo con anuncios de sobra (`price_model.py`)."""

    def __init__(self, rows: list[MarketRow], pool: list[MarketRow], duplicates: dict[int, int]) -> None:
        in_country = Counter(row.country for row in pool)
        self._countries = [country for country, cars in in_country.items() if cars >= MIN_COMPARABLES]
        self._duplicates = duplicates
        self._pool = pool
        self._listed = {row.listing_id: row for row in pool}
        self._model = PriceModel(pool)
        self.photo_slope, self.usual_photo = self._model.photo_slope, self._model.usual_photo
        self._values = dict(zip((row.listing_id for row in rows), self._calculate(rows), strict=True))
        self._rows = {row.listing_id: row for row in rows}

    def _calculate(self, rows: list[MarketRow]) -> list[tuple[dict[str, Estimate], Counter]]:
        own_ads = [self._duplicates.get(row.listing_id, row.listing_id) for row in rows]
        estimates = self._model.estimate(rows, self._countries, own_ads)
        counts = _count_comparables(rows, self._pool)
        for row, own_ad, count in zip(rows, own_ads, counts, strict=True):
            own = self._listed.get(own_ad)
            if own is not None and _is_similar(row, own, strict=False):
                count[own.country] -= 1
        return list(zip(estimates, counts, strict=True))

    def __call__(self, row: MarketRow) -> tuple[dict[str, Estimate], Counter]:
        if self._rows.get(row.listing_id) == row:
            return self._values[row.listing_id]
        return self._calculate([row])[0]


def _learned_valuation(estimates: list[Estimate], *, comparables: int, everywhere: int) -> Valuation | None:
    """Media de las estimaciones de uno o varios países, si es de fiar.

    El modelo aprende de todos los países: los comparables que exige pueden ser de
    cualquiera (`everywhere`). Si en el del valor hay pocos, ya lo dice el error esperado.
    """
    sd = sum(estimate.sd for estimate in estimates) / len(estimates)
    if everywhere < MIN_COMPARABLES or sd > _MAX_SD:
        return None
    dealer = sum(estimate.log_dealer for estimate in estimates) / len(estimates)
    can_sell = everywhere >= MIN_SALE_COMPARABLES and sd <= _MAX_SALE_SD
    return Valuation(
        value=math.exp(sum(estimate.log_value for estimate in estimates) / len(estimates)),
        comparables=comparables,
        confidence=CONFIDENCE_HIGH if sd <= _HIGH_CONFIDENCE_SD else CONFIDENCE_MEDIUM,
        countries=len(estimates),
        sale_value=math.exp(dealer - _SALE_SDS * sd) if can_sell else None,
    )


class MarketModels:
    """Los modelos locales y el europeo, construidos sobre los mismos anuncios.

    Con 30 coches o más del mismo modelo se aprende el precio de todos ellos juntos
    (`price_model.py`); con menos, se ajustan los comparables uno a uno.
    """

    def __init__(self, rows: list[MarketRow]) -> None:
        # No son precios de venta: ni se enseñan ni valoran a otros.
        self.impossible = find_impossible_prices(rows)
        rows = [row for row in rows if row.listing_id not in self.impossible]
        self._rows: dict[tuple[str, str], list[MarketRow]] = defaultdict(list)
        for row in rows:
            if not row.has_problem and row.year:
                self._rows[row.brand, row.model].append(row)
        self._learned: tuple[tuple[str, str], _LearnedPrices] | None = None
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

    def pool(self, brand: str, model: str) -> list[MarketRow]:
        """Anuncios que sirven de comparables para un modelo."""
        return self._pool.get((brand, model), [])

    def row(self, brand: str, model: str, listing_id: int) -> MarketRow | None:
        """Un anuncio valorable, esté o no entre los comparables."""
        return next((r for r in self._rows.get((brand, model), []) if r.listing_id == listing_id), None)

    def photo_effect(self, row: MarketRow) -> float | None:
        """Cuánto suben o bajan las fotos el valor frente a la mediana de su modelo."""
        learned = self._learned_prices(row)
        if learned is not None and row.photo_value is not None:
            return round(math.exp(learned.photo_slope * (row.photo_value - learned.usual_photo)) - 1, 4)
        reference = self._photo_reference.get((row.brand, row.model))
        if row.photo_value is None or reference is None:
            return None
        return round(math.exp(_photo_adjustment(row.photo_value - reference)) - 1, 4)

    def _learned_prices(self, row: MarketRow) -> _LearnedPrices | None:
        key = row.brand, row.model
        pool = self._pool.get(key, [])
        if len(pool) < MIN_CARS or not row.year:
            return None
        if self._learned is None or self._learned[0] != key:
            # Solo se guarda uno: cada modelo ocupa decenas de MB.
            self._learned = None
            self._learned = key, _LearnedPrices(self._rows[key], pool, self.duplicates)
        return self._learned[1]

    def _selected(self, row: MarketRow, pool: list[MarketRow]) -> tuple[bool, list[MarketRow], list[MarketRow]]:
        """Con qué coches de `pool` se compara uno a uno: si son muy parecidos, los
        elegidos y los muy parecidos que hay."""
        close = [other for other in pool if _is_comparable(row, other, strict=True)]
        wide = close
        if len(close) < MIN_SALE_COMPARABLES:
            wide = [other for other in pool if _is_comparable(row, other, strict=False)]
        # Mejor pocos coches muy parecidos que unos pocos más algo distintos,
        # salvo que con estos se llegue a los necesarios para hablar de venta.
        use_wide = len(wide) >= MIN_SALE_COMPARABLES or len(close) < MIN_COMPARABLES
        strict, comps = (wide is close, wide) if use_wide else (True, close)
        return strict, comps, close

    def _value(self, row: MarketRow, pool: list[MarketRow], *, per_country: bool) -> Valuation | None:
        if not row.year:
            return None
        strict, comps, close = self._selected(row, pool)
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

    def comparables(self, row: MarketRow) -> tuple[bool, dict[str, list[MarketRow]]]:
        """Los coches que respaldan el valor de `row` en cada país, los más parecidos primero.

        Son los mismos que cuenta el análisis. El primer dato dice si el precio se ha
        aprendido de todo el modelo: entonces estos son los parecidos, no los únicos.
        """
        key = row.brand, row.model
        pool = self.pool(*key)
        if row.has_problem or not row.year or not pool:
            return False, {}
        by_country: dict[str, list[MarketRow]] = defaultdict(list)
        for other in pool:
            by_country[other.country].append(other)
        learned = len(pool) >= MIN_CARS
        if learned:
            own_ad = self.duplicates.get(row.listing_id, row.listing_id)
            found = {
                country: [o for o in cars if o.listing_id != own_ad and _is_similar(row, o, strict=False)]
                for country, cars in by_country.items()
            }
        else:
            found = {country: self._selected(row, cars)[1] for country, cars in by_country.items()}
        weights = self._version_weights[key]
        for country, cars in found.items():
            ranked = zip(cars, weights(row, cars), strict=True)
            found[country] = [
                o for o, _ in sorted(ranked, key=lambda p: (-_similarity(row, p[0]) * p[1], p[0].listing_id))
            ]
        return learned, {country: cars for country, cars in found.items() if cars}

    def local(self, row: MarketRow) -> dict[str, Valuation]:
        """Valor del coche en cada país que tenga comparables suficientes."""
        learned = self._learned_prices(row)
        if learned is not None:
            estimates, comparables = learned(row)
            everywhere = comparables.total()
            found = {
                country: _learned_valuation([estimate], comparables=comparables[country], everywhere=everywhere)
                for country, estimate in estimates.items()
            }
            return {country: value for country, value in found.items() if value is not None}
        by_country: dict[str, list[MarketRow]] = defaultdict(list)
        for other in self._pool.get((row.brand, row.model), []):
            by_country[other.country].append(other)
        values = {
            country: self._value(row, pool, per_country=False) for country, pool in by_country.items()
        }
        return {country: value for country, value in values.items() if value is not None}

    def european(self, row: MarketRow) -> Valuation | None:
        """Valor europeo; exige al menos dos países para no ser un modelo local."""
        learned = self._learned_prices(row)
        if learned is not None:
            estimates, comparables = learned(row)
            if len(estimates) < 2:
                return None
            everywhere = comparables.total()
            return _learned_valuation([*estimates.values()], comparables=everywhere, everywhere=everywhere)
        value = self._value(row, self._pool.get((row.brand, row.model), []), per_country=True)
        return value if value is not None and value.countries >= 2 else None


def _import_estimate(row: MarketRow, target: str, region: str | None = None) -> ImportEstimate | None:
    return estimate_import(
        region=settings.buyer_region if region is None else region,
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
        "seller_fees": row.seller_fees,
    }
    if row.listing_id in models.impossible:
        analysis["excluded"] = IMPOSSIBLE_PRICE
        analysis["warnings"].append("suspicious_price")
    if analysis["excluded"]:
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
    if row.km is not None and row.km <= _MIN_USED_KM:
        analysis["warnings"].append("unregistered")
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
            total = row.price + row.seller_fees + estimate.total_import_cost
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
_OWN_FIELDS = ("fuel", "transmission", "power_kw", "co2_g_km")


def fetch_market_rows(session: Session, vehicles: list[tuple[str, str]] | None = None) -> list[MarketRow]:
    """Anuncios vivos con su último precio, en una sola consulta.

    Solo pide los datos que usa el modelo: el plan gratuito de Neon limita el tráfico.
    Con `vehicles` (marca y modelo tal como están guardados) trae solo esos.
    """
    raw = ListingSnapshot.raw_data
    newest = (
        select(
            ListingSnapshot.listing_id,
            ListingSnapshot.price,
            ListingSnapshot.mileage,
            ListingSnapshot.title.op("~*")(_AUCTION_PATTERN).label("auction"),
            func.coalesce(raw["variant"].astext, ListingSnapshot.title).label("version"),
            *(raw[name].astext.label(name) for name in ("year", *_OWN_FIELDS, "weight_kg", "financed_price")),
            raw["specs"].label("specs"),
            func.extract("year", ListingSnapshot.scraped_at).label("seen_in"),
        )
        .distinct(ListingSnapshot.listing_id)
        .order_by(
            ListingSnapshot.listing_id,
            ListingSnapshot.scraped_at.desc(),
            ListingSnapshot.id.desc(),
        )
    )
    if vehicles is not None:
        # Dentro de la subconsulta: así no recorre las instantáneas de toda la base.
        newest = newest.where(
            ListingSnapshot.listing_id.in_(
                select(Listing.id)
                .join(Vehicle, Vehicle.id == Listing.vehicle_id)
                .where(tuple_(Vehicle.brand, Vehicle.model).in_(vehicles))
            )
        )
    latest = newest.subquery()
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
            text["seller_fees"].astext.label("seller_fees"),
            latest.c.price,
            latest.c.mileage,
            latest.c.auction,
            latest.c.weight_kg,
            latest.c.financed_price,
            latest.c.version,
            latest.c.specs,
            Listing.seller_type,
            Vehicle.brand,
            Vehicle.model,
            case(
                (latest.c.year.is_not(None), latest.c.year),
                # Sin año ni kilómetros está a estrenar: aún no tiene matrícula.
                (func.coalesce(latest.c.mileage, 0) <= _MIN_USED_KM, cast(latest.c.seen_in, Text)),
                else_=cast(Vehicle.year, Text),
            ).label("year"),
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
                seller_type=r.seller_type,
                specs=r.specs or {},
                seller_fees=float(r.seller_fees or 0),
            )
        )
    return rows


def _other_regions(row: MarketRow, sale: float, import_cost: float | None, profiles: dict) -> dict:
    """Comunidades donde las cuentas cambian: coste de importar y margen neto por perfil.

    Solo lo que difiere de `settings.buyer_region`, para no engordar la base: el ITP
    cambia al comprar a un particular y el de matriculación, con mucho CO₂.
    """
    found = {}
    # Lo que no depende de la comunidad se calcula una vez.
    costs: dict[tuple, tuple] = {}
    for region in TRANSFER_TAX:
        cost = None if import_cost is None else _import_estimate(row, "ES", region).total_import_cost
        key = (cost, transfer_tax_rate(region))
        if key not in costs:
            margin = round(sale - row.price - row.seller_fees - (cost or 0.0), 2)
            costs[key] = cost, {
                buyer: round(
                    margin
                    - estimate_resale(
                        sale_price=sale,
                        purchase_price=row.price,
                        buyer=buyer,
                        country=row.country,
                        private_seller=row.seller_type == "private",
                        import_cost=(cost or 0.0) + row.seller_fees,
                        region=region,
                    ).total,
                    2,
                )
                for buyer in BUYERS
            }
        cost, nets = costs[key]
        changed = {buyer: net for buyer, net in nets.items() if net != profiles[buyer]["net_margin"]}
        if cost != import_cost:
            changed["import_cost"] = cost
        if changed:
            found[region] = changed
    return found


def _listing_values(row: MarketRow, analysis: dict) -> dict:
    """Columnas de `listings` derivadas del análisis (las usan filtros y orden)."""
    own = analysis["own_value"]
    trusted = not {"suspicious_price", "auction"} & set(analysis["warnings"])
    # A estrenar: al revenderlo ya es usado, y su precio depende de extras que no se ven.
    new = "unregistered" in analysis["warnings"]
    sale = analysis["markets"].get("ES", {}).get("sale_value")
    if sale is not None:
        sale = round(max(sale - row.repair.cost, 0.0), 2)

    import_cost = total_cost = None
    if row.country != "ES" and not row.has_problem:
        import_cost = _import_estimate(row, "ES").total_import_cost  # España siempre se calcula
        total_cost = round(row.price + row.seller_fees + import_cost, 2)

    margin = net_margin = score = None
    # El IVA de un coche casi nuevo solo se paga al importarlo.
    vat_risk = row.country != "ES" and "new_vehicle_vat" in analysis["warnings"]
    if sale and row.clean and trusted and not vat_risk and not new:
        margin = round(sale - (row.price + row.seller_fees if total_cost is None else total_cost), 2)
        score = round(margin / sale, 6)
        analysis["profiles"] = {}
        for buyer in BUYERS:
            resale = estimate_resale(
                sale_price=sale,
                purchase_price=row.price,
                buyer=buyer,
                country=row.country,
                private_seller=row.seller_type == "private",
                import_cost=(import_cost or 0.0) + row.seller_fees,
                region=settings.buyer_region,
            )
            analysis["profiles"][buyer] = {
                "net_margin": round(margin - resale.total, 2),
                "resale_costs": resale.as_dict(),
            }
        analysis["regions"] = _other_regions(row, sale, import_cost, analysis["profiles"])
        chosen = analysis["profiles"][settings.buyer_profile]
        net_margin, analysis["resale_costs"] = chosen["net_margin"], chosen["resale_costs"]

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
    # Los de cada modelo, seguidos: así el motor lo aprende una sola vez.
    for row in sorted(rows, key=lambda row: (row.brand, row.model)):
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
        "impossible_prices": len(models.impossible),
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
