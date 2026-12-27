"""Precio de un coche aprendido de todos los anuncios de su modelo, de cualquier país.

Es una regresión por procesos gaussianos: el precio de un coche se deduce de los demás, y
cada uno pesa según lo que se le parece. Qué parecido importa y cuánto (`KERNEL`) se ajustó
con anuncios reales; la medición está en `docs/MODELOS_DE_MERCADO.md`.

Frente a comparar solo con los coches casi iguales del mismo país:

- Aprende de los demás países cuánto valen el año, los kilómetros o el acabado, y del propio,
  su nivel de precios. Sirve también donde hay pocos anuncios.
- Dice cuánto puede fallar (`Estimate.sd`), y ese margen de error se cumple.

Los precios raros (relleno, erratas) apenas cuentan: el peso baja con lo que se apartan.
"""

import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

import numpy as np

# Con menos coches no se puede aprender qué influye en el precio.
MIN_CARS = 30
# El cálculo crece con el cubo de los coches, y el servidor tiene 512 MB y 0,2 CPU. A partir
# de aquí más anuncios casi no mejoran el resultado: se usan los más nuevos.
MAX_CARS = 1000

_NEW_CAR_KM = 10
_TYPICAL_KM_PER_YEAR = 14_000
_MAX_TYPICAL_KM = 250_000
# Menos es una errata ("235 km" en un coche de 12 años) y se toman los habituales.
_MIN_KM_PER_YEAR = 500
_TYPICAL_POWER_KW = 110.0
# Cuántas desviaciones se puede apartar un precio antes de perder peso.
_OUTLIER_SDS = 2.5
_ROUNDS = 3
_BLOCK = 256  # coches que se valoran a la vez: limita la memoria

# Varianza (en logaritmo del precio) que explica cada parecido, y a qué distancia se pierde.
KERNEL = {
    "year": 1.1, "year_scale": 3.9, "km": 0.001, "km_scale": 0.93, "power": 0.029, "power_scale": 0.47,
    "trend": 0.0081, "photo": 0.38,
    "version": 0.0011, "version_year": 0.0032, "alike": 0.0095,
    "country": 0.0051, "country_year": 0.0024,
    "fuel": 0.001, "fuel_year": 0.00081, "gearbox": 0.22, "seller": 0.02, "body": 0.0058, "trim": 0.0016,
    "generation": 0.0081, "generation_year": 0.011, "engine": 0.0056, "engine_year": 0.004,
    "noise": 0.004, "noise_age": 1.0, "noise_km": 0.71, "noise_private": 0.63,
}
_AMPLITUDES = (
    *("year", "km", "power", "version", "country", "country_year", "alike"),
    *("fuel", "gearbox", "seller", "generation", "body", "engine", "trim"),
    *("fuel_year", "generation_year", "engine_year", "version_year"),
)


class Car(Protocol):
    listing_id: int
    country: str
    price: float
    year: int
    km: int | None
    fuel: str | None
    transmission: str | None
    power_kw: float | None
    photo_value: float | None
    version: str | None
    seller_type: str | None
    specs: dict


@dataclass(frozen=True, slots=True)
class Estimate:
    log_value: float  # lo que pediría un vendedor como el de este anuncio
    log_dealer: float  # lo que pediría un profesional
    sd: float  # error esperado del de profesional, en logaritmo: 0.10 es un 10 %

    @property
    def value(self) -> float:
        return math.exp(self.log_value)

    def dealer_price(self, sds: float) -> float:
        """Precio de profesional, `sds` desviaciones por debajo del valor."""
        return math.exp(self.log_dealer - sds * self.sd)


def version_words(version: str | None) -> frozenset[str]:
    words = re.findall(r"[^\W_]+", (version or "").lower())
    return frozenset(word for word in words if len(word) > 1 or word.isdigit())


def _gearbox(car: Car) -> str | None:
    if car.transmission is None:
        return None
    return "manual" if car.transmission == "manual" else "automatic"


# Datos que dos coches comparten o no.
_CATEGORIES = {
    "fuel": lambda car: car.fuel,
    "gearbox": _gearbox,
    "seller": lambda car: car.seller_type,
    "generation": lambda car: car.specs.get("generation"),
    "body": lambda car: car.specs.get("body"),
    "engine": lambda car: car.specs.get("engine"),
    "trim": lambda car: car.specs.get("trim"),
}


class _Features:
    """Los datos de unos coches, en columnas."""

    def __init__(self, cars: Sequence[Car], reference: "_Features | None" = None) -> None:
        self.year = np.array([car.year + (car.specs.get("month", 6.5) - 0.5) / 12 for car in cars])
        age = np.maximum(datetime.now(timezone.utc).year + 1 - self.year, 0)
        typical = np.where(age < 1.2, _NEW_CAR_KM, np.minimum(_TYPICAL_KM_PER_YEAR * age, _MAX_TYPICAL_KM))
        km = np.array([np.nan if car.km is None else car.km for car in cars], float)
        km[km < _MIN_KM_PER_YEAR * (age - 3)] = np.nan
        self.age = age
        self.km = np.where(np.isnan(km), typical, km) / 10_000

        power = np.array([car.power_kw or np.nan for car in cars], float)
        photo = np.array([np.nan if car.photo_value is None else car.photo_value for car in cars], float)
        self.usual_power = reference.usual_power if reference else _median(power, _TYPICAL_POWER_KW)
        self.usual_photo = reference.usual_photo if reference else _median(photo, 0.0)
        self.log_power = np.log(np.where(np.isnan(power), self.usual_power, power))
        self.photo = np.where(np.isnan(photo), 0.0, photo - self.usual_photo)

        self.country = np.array([car.country for car in cars])
        self.categories = {name: [get(car) for car in cars] for name, get in _CATEGORIES.items()}
        self.words = [version_words(car.version) for car in cars]

    def noise(self, *, as_dealer: bool = False) -> np.ndarray:
        """Lo que varía el precio de coches iguales: más cuanto más viejos y usados, y más
        entre particulares."""
        k = KERNEL
        exponent = k["noise_age"] * (self.age - 6) / 10 + k["noise_km"] * (self.km - 10) / 10
        if not as_dealer:
            exponent = exponent + k["noise_private"] * np.array(
                [seller != "dealer" for seller in self.categories["seller"]], float
            )
        return k["noise"] * np.exp(np.clip(exponent, -3, 3))

    def trends(self) -> tuple[tuple[np.ndarray, float, float], ...]:
        """Lo que sube o baja el precio de forma continua, con su centro y su escala."""
        return (self.year, 2018, 5), (self.km, 10, 8), (self.log_power, 4.7, 0.4)


def _median(values: np.ndarray, default: float) -> float:
    known = values[~np.isnan(values)]
    return float(np.median(known)) if known.size else default


def _same(a: list, b: list) -> np.ndarray:
    """1 donde coinciden. Los que no lo dicen forman su propio grupo: si cada uno contara como
    distinto de todos, un dato que falta en todos los anuncios parecería incertidumbre."""
    codes: dict = {}
    left = np.array([codes.setdefault(value, len(codes)) for value in a])
    right = np.array([codes.setdefault(value, len(codes)) for value in b])
    return (left[:, None] == right[None]).astype(np.float32)


def _near(a: np.ndarray, b: np.ndarray, scale: float) -> np.ndarray:
    return np.exp(-0.5 * ((a[:, None] - b[None]) / scale) ** 2).astype(np.float32)


class _Vocabulary:
    """Las palabras raras de una versión dicen más que las comunes ("RS6" frente a "TDI")."""

    def __init__(self, words: list[frozenset[str]]) -> None:
        counts = Counter(word for car in words for word in car)
        known = [word for word, count in counts.items() if count >= 2]
        self._index = {word: i for i, word in enumerate(known)}
        self._weight = {
            word: math.sqrt(max(math.log((len(words) + 1) / (counts[word] + 0.5)), 0.0)) for word in known
        }

    def vectors(self, words: list[frozenset[str]]) -> np.ndarray:
        matrix = np.zeros((len(words), len(self._index) + 1), np.float32)
        for i, car in enumerate(words):
            for word in car & self._index.keys():
                matrix[i, self._index[word]] = self._weight[word]
        return matrix / np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-6)


def _sample(cars: Sequence[Car]) -> list[Car]:
    """Los más nuevos, por turnos entre países para que el que más tiene no deje sin sitio."""
    seen: Counter = Counter()
    turns = []
    for car in sorted(cars, key=lambda car: -car.listing_id):
        turns.append((seen[car.country], -car.listing_id, car))
        seen[car.country] += 1
    return [car for *_, car in sorted(turns, key=lambda turn: turn[:2])[:MAX_CARS]]


class PriceModel:
    """Los precios de un modelo de coche. `cars` son anuncios con precio creíble."""

    def __init__(self, cars: Sequence[Car]) -> None:
        cars = _sample(cars)
        self._position = {car.listing_id: i for i, car in enumerate(cars)}
        self._features = _Features(cars)
        self._vocabulary = _Vocabulary(self._features.words)
        self._word_vectors = self._vocabulary.vectors(self._features.words)

        shared, by_country = self._similarity(self._features)
        same_country = self._features.country[:, None] == self._features.country[None]
        covariance = (shared + by_country * same_country).astype(float)
        np.fill_diagonal(covariance, self._variance(self._features))

        prices = np.log([car.price for car in cars])
        self._level = float(np.median(prices))
        usual_noise = self._features.noise()
        noise = usual_noise
        for round_ in range(_ROUNDS):
            self._inverse = np.linalg.inv(covariance + np.diag(noise))
            self._weights = self._inverse @ (prices - self._level)
            if round_ < _ROUNDS - 1:
                # Error al predecir cada coche con los demás, en desviaciones de lo esperado.
                precision = np.diag(self._inverse)
                expected = np.sqrt(np.maximum(1 / precision - noise + usual_noise, 1e-6))
                errors = self._weights / precision / expected
                usual = max(1.4826 * float(np.median(np.abs(errors))), 1e-3)
                noise = usual_noise * np.minimum(1 + (errors / (_OUTLIER_SDS * usual)) ** 2, 1e3)

    @staticmethod
    def _variance(cars: _Features) -> np.ndarray:
        """Covarianza de cada coche consigo mismo."""
        k = KERNEL
        fixed = 4 + sum(k[name] for name in _AMPLITUDES)
        return (
            fixed
            + k["trend"] * sum(((x - center) / scale) ** 2 for x, center, scale in cars.trends())
            + k["photo"] * cars.photo**2
        )

    def _similarity(self, other: _Features) -> tuple[np.ndarray, np.ndarray]:
        """Covarianza de `other` con los coches del modelo: la común a todos los países y
        la que se añade si son del mismo."""
        mine, k = self._features, KERNEL
        year = _near(other.year, mine.year, k["year_scale"])
        km = _near(np.sqrt(other.km + 1), np.sqrt(mine.km + 1), k["km_scale"])
        power = _near(other.log_power, mine.log_power, k["power_scale"])
        words = (
            self._word_vectors if other is mine else self._vocabulary.vectors(other.words)
        ) @ self._word_vectors.T
        same = {name: _same(other.categories[name], mine.categories[name]) for name in _CATEGORIES}

        shared = np.full(year.shape, 4, np.float32)
        for (a, center, scale), (b, *_) in zip(other.trends(), mine.trends(), strict=True):
            shared += k["trend"] * np.outer((a - center) / scale, (b - center) / scale).astype(np.float32)
        shared += k["photo"] * np.outer(other.photo, mine.photo).astype(np.float32)
        shared += k["year"] * year + k["km"] * km + k["power"] * power + k["version"] * words
        for name, equal in same.items():
            shared += k[name] * equal
        for name in ("fuel", "generation", "engine"):
            shared += k[f"{name}_year"] * same[name] * year
        shared += k["version_year"] * words * year
        # Coches casi iguales en todo.
        alike = k["alike"] * year * km * power * same["fuel"] * (0.3 + 0.7 * words)
        shared += 0.5 * alike
        return shared, k["country"] + k["country_year"] * year + 0.5 * alike

    @property
    def photo_slope(self) -> float:
        """Cuánto cambia el logaritmo del precio por cada punto de la nota de las fotos."""
        return KERNEL["photo"] * float(self._features.photo @ self._weights)

    @property
    def usual_photo(self) -> float:
        return self._features.usual_photo

    def estimate(
        self, cars: Sequence[Car], countries: Sequence[str], own_ads: Sequence[int]
    ) -> list[dict[str, Estimate]]:
        """Valor de cada coche en cada país, sin contar nunca con su propio anuncio.

        `own_ads` dice cuál es: en un coche repetido, el anuncio que lo representa.
        """
        result: list[dict[str, Estimate]] = []
        for start in range(0, len(cars), _BLOCK):
            block = slice(start, start + _BLOCK)
            result += self._estimate(cars[block], countries, own_ads[block])
        return result

    def _estimate(
        self, cars: Sequence[Car], countries: Sequence[str], own_ads: Sequence[int]
    ) -> list[dict[str, Estimate]]:
        other = _Features(cars, self._features)
        shared, by_country = self._similarity(other)
        rows = np.arange(len(cars))
        position = np.array([self._position.get(ad, -1) for ad in own_ads])
        listed = position >= 0
        diagonal = np.diag(self._inverse)[position]
        # Lo que aporta el propio anuncio, para quitarlo.
        own_weight = np.where(listed, self._weights[position] / diagonal, 0.0)

        dealers = np.array([seller == "dealer" for seller in self._features.categories["seller"]], float)
        dealer_level = dealers @ self._weights - (dealers @ self._inverse)[position] * own_weight
        same_seller = _same(other.categories["seller"], self._features.categories["seller"]).astype(float)
        seller_level = same_seller @ self._weights - (same_seller @ self._inverse)[rows, position] * own_weight
        to_dealer = KERNEL["seller"] * (dealer_level - seller_level)

        prior, noise = self._variance(other), other.noise(as_dealer=True)
        result: list[dict[str, Estimate]] = [{} for _ in cars]
        for country in countries:
            covariance = (shared + by_country * (self._features.country == country)).astype(float)
            projected = covariance @ self._inverse
            own = np.where(listed, projected[rows, position], 0.0)
            mean = self._level + covariance @ self._weights - own * own_weight
            explained = np.einsum("ij,ij->i", projected, covariance) - np.where(listed, own**2 / diagonal, 0.0)
            variance = np.maximum(prior - explained, 0) + noise
            for i, (value, extra, spread) in enumerate(zip(mean, to_dealer, np.sqrt(variance), strict=True)):
                result[i][country] = Estimate(float(value), float(value + extra), float(spread))
        return result
