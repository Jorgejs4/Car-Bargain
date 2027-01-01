"""Impuestos de matriculación de coches usados importados, por país.

Cada función devuelve euros, o `None` si falta un dato que el impuesto necesita:
nunca se inventa. De los anuncios solo se conoce el año de matriculación, así que se
supone el último mes de ese año: el coche más nuevo posible y, por tanto, el impuesto
más alto.

Fuentes, leídas el 27 de diciembre de 2026:

- España: Ley 38/1992, art. 70 (texto consolidado del BOE).
- Francia: BOI-AIS-MOB-10-20-40 y fichas F35947 y F35950 de service-public.
- Países Bajos: «Bpm-tarieven (vanaf 1993)» y tabla de depreciación de Belastingdienst.
- Italia: IPT del DM 435/1998 y tarifas del PRA, según ACI y prensa del motor.
"""

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True, slots=True)
class TaxedCar:
    """Lo que miran los impuestos de matriculación."""

    price: float
    year: int | None = None  # primera matriculación
    co2_g_km: float | None = None
    fuel: str | None = None
    power_kw: float | None = None
    weight_kg: float | None = None
    region: str = ""  # comunidad de quien matricula, en España

    def months_old(self, today: date) -> int:
        """Meses cumplidos, suponiendo que se matriculó en diciembre."""
        return max((today.year - self.year) * 12 + today.month - 12, 0)


# Comunidades con tipo propio desde 200 g/km (o sin acreditar): Hacienda, «Tributación
# autonómica. Medidas 2026», capítulo I, p. 33. Cantabria sube además el tramo 160-200,
# pero lo deja en el 9,75 % estatal.
SPAIN_TOP_RATE = {"AS": 0.16, "CB": 0.15, "CT": 0.16, "IB": 0.16, "MC": 0.159, "VC": 0.16}


def spain(car: TaxedCar, today: date) -> float:
    """IEDMT por CO₂, con el tipo de la comunidad si lo tiene.

    Hasta 120 g/km exento; más de 120 y menos de 160, 4,75 %; desde 160 y menos de
    200, 9,75 %; desde 200 o sin acreditar, 14,75 %.
    """
    co2 = car.co2_g_km
    if co2 is None or co2 >= 200:
        rate = SPAIN_TOP_RATE.get(car.region, 0.1475)
    elif co2 >= 160:
        rate = 0.0975
    elif co2 > 120:
        rate = 0.0475
    else:
        rate = 0.0
    # Se usa el precio de compra como valor de mercado. Hacienda puede aplicar sus
    # tablas si dan un valor superior.
    return car.price * rate


def germany(car: TaxedCar, today: date) -> float:
    """Alemania no tiene impuesto de matriculación, solo tasas."""
    return 0.0


# --- Francia -----------------------------------------------------------------

# Los baremos WLTP repiten la misma escala, que cada año empieza 5 g/km antes.
# Euros por cada gramo a partir del umbral; pasado el último, la cuota máxima.
_FR_START = (
    50, 75, 100, 125, 150, 170, 190, 210, 230, 240, 260, 280, 310, 330, 360, 400, 450, 540,
    650, 740, 818, 898, 983, 1074, 1172, 1276, 1386, 1504, 1629, 1761, 1901, 2049, 2205, 2370,
    2544, 2726, 2918, 3119, 3331, 3552, 3784, 4026, 4279, 4543, 4818, 5105, 5404, 5715,
)  # fmt: skip
_FR_2021 = _FR_START + (
    6039, 6375, 6724, 7086, 7462, 7851, 8254, 8671, 9103, 9550, 10011, 10488, 10980, 11488,
    12012, 12552, 13109, 13682, 14273, 14881, 15506, 16149, 16810, 17490, 18188, 18905, 19641,
    20396, 21171, 21966, 22781, 23616, 24472, 25349, 26247, 27166, 28107, 29070, 30056, 31063,
    32094, 33147, 34224, 35324, 36447, 37595, 38767, 39964, 41185, 42431, 43703, 45000, 46323,
    47672, 49047,
)  # fmt: skip
_FR_2024 = _FR_START + (
    6126, 6537, 7248, 7959, 8770, 9681, 10692, 11803, 13014, 14325, 15736, 17247, 18858, 20569,
    22380, 24291, 26302, 28413, 30624, 32935, 35346, 37857, 40468, 43179, 45990, 48901, 51912,
    55023, 58134, 61245, 64356, 67467, 70578, 73689, 76800, 79911,
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class _FrenchScale:
    threshold: int  # primer g/km que paga
    amounts: tuple[int, ...]
    maximum: int
    # Peso: (kg desde los que se cobra, euros por kg de ese tramo).
    weight: tuple[tuple[int, int], ...] = ()


# Por año de primera matriculación, en Francia o fuera. En 2025 cambió el 1 de marzo:
# sin saber el mes se usa el segundo baremo, que es el más caro.
_FR_SCALES = {
    2021: _FrenchScale(133, _FR_2021, 30_000),
    2022: _FrenchScale(128, _FR_2021, 40_000, ((1800, 10),)),
    2023: _FrenchScale(123, _FR_2021, 50_000, ((1800, 10),)),
    2024: _FrenchScale(
        118, _FR_2024, 60_000, ((1600, 10), (1800, 15), (1900, 20), (2000, 25), (2100, 30))
    ),
    2025: _FrenchScale(
        113, _FR_2024, 70_000, ((1600, 10), (1800, 15), (1900, 20), (2000, 25), (2100, 30))
    ),
    2026: _FrenchScale(
        108, _FR_2024, 80_000, ((1500, 10), (1700, 15), (1800, 20), (1900, 25), (2000, 30))
    ),
}
_FR_EXEMPT_BEFORE = 2015
# Kilos que se descuentan a los híbridos al calcular el malus por peso.
_FR_HYBRID_RELIEF = {"hybrid": 100, "plug-in-hybrid": 200}
_FR_HYBRID_RELIEF_FROM = 2024
# (meses cumplidos al empezar el tramo, rebaja). La ley cuenta los meses empezados.
_FR_DISCOUNT = (
    (0, 0.03), (3, 0.06), (6, 0.09), (9, 0.12), (12, 0.16), (18, 0.20), (24, 0.28), (36, 0.33),
    (48, 0.38), (60, 0.43), (72, 0.48), (84, 0.53), (96, 0.58), (108, 0.64), (120, 0.70),
    (132, 0.76), (144, 0.82), (156, 0.88), (168, 0.94), (180, 1.0),
)  # fmt: skip


def _bracket(table, value):
    """Fila de la tabla en la que cae `value`; la tabla va por inicio de tramo."""
    return table[bisect_right([row[0] for row in table], value) - 1]


def france(car: TaxedCar, today: date) -> float | None:
    """Malus por CO₂ y por peso, con la rebaja por antigüedad.

    Sin baremo oficial leído para las matriculaciones de 2015 a 2020, esos coches
    quedan sin calcular. Desde 2022 hace falta también el peso.
    """
    if car.year is None:
        return None
    if car.fuel in {"electric", "hydrogen"} or car.year < _FR_EXEMPT_BEFORE:
        return 0.0
    scale = _FR_SCALES.get(car.year)
    if scale is None or car.co2_g_km is None or (scale.weight and car.weight_kg is None):
        return None

    step = int(car.co2_g_km) - scale.threshold
    if step < 0:
        tax = 0.0
    else:
        tax = float(scale.amounts[step] if step < len(scale.amounts) else scale.maximum)
        tax = min(tax, scale.maximum)
    if scale.weight:
        weight = car.weight_kg
        if car.year >= _FR_HYBRID_RELIEF_FROM:
            weight -= _FR_HYBRID_RELIEF.get(car.fuel, 0)
        ends = [start for start, _ in scale.weight[1:]] + [float("inf")]
        for (start, per_kg), end in zip(scale.weight, ends, strict=True):
            tax += max(min(weight, end) - start, 0) * per_kg
    # Los dos impuestos juntos no pasan de la cuota máxima por CO₂.
    tax = min(tax, scale.maximum)
    return tax * (1 - _bracket(_FR_DISCOUNT, car.months_old(today))[1])


# --- Países Bajos ------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _DutchTariff:
    # (g/km desde, cuota al empezar el tramo, euros por gramo)
    regular: tuple[tuple[int, int, int], ...]
    diesel_from: int
    diesel_per_gram: float
    # Tarifa propia de los enchufables, que solo existió de 2017 a 2024.
    plug_in: tuple[tuple[int, int, int], ...] | None = None


_NL_TARIFFS = {
    2015: _DutchTariff(
        ((0, 0, 0), (1, 175, 6), (82, 667, 69), (110, 2599, 112), (160, 8199, 217), (180, 12539, 434)),
        70, 86.0,
    ),
    2016: _DutchTariff(
        ((0, 0, 0), (1, 175, 6), (79, 649, 69), (106, 2512, 124), (155, 8588, 239), (174, 13129, 478)),
        67, 86.43,
    ),
    2017: _DutchTariff(
        ((0, 0, 0), (1, 353, 2), (76, 505, 66), (102, 2221, 145), (150, 9181, 238), (168, 13465, 475)),
        65, 86.69, ((0, 0, 20), (30, 600, 90), (50, 2400, 300)),
    ),
    2018: _DutchTariff(
        ((0, 0, 0), (1, 356, 2), (73, 502, 63), (98, 2077, 139), (144, 8471, 229), (162, 12593, 458)),
        63, 87.38, ((0, 0, 19), (30, 570, 87), (50, 2310, 289)),
    ),
    2019: _DutchTariff(
        ((0, 0, 0), (1, 360, 2), (71, 502, 60), (95, 1942, 131), (139, 7706, 215), (156, 11361, 429)),
        61, 88.43, ((0, 0, 27), (30, 810, 113), (50, 3070, 271)),
    ),
    # 2020 tuvo dos tarifas: la del primer semestre, con CO₂ NEDC, y la del segundo, WLTP.
    2020: _DutchTariff(
        ((0, 0, 0), (1, 366, 2), (68, 502, 59), (91, 1859, 129), (133, 7277, 212), (150, 10881, 424)),
        59, 89.85, ((0, 0, 27), (30, 810, 111), (50, 3030, 267)),
    ),
    2021: _DutchTariff(
        ((0, 0, 0), (1, 372, 1), (86, 458, 60), (111, 1958, 132), (155, 7766, 216), (172, 11438, 432)),
        77, 83.59, ((0, 0, 24), (34, 816, 84), (60, 3000, 202)),
    ),
    2022: _DutchTariff(
        ((0, 0, 0), (1, 376, 1), (84, 460, 62), (109, 2010, 137), (152, 7901, 224), (168, 11485, 448)),
        75, 86.67, ((0, 0, 24), (34, 816, 85), (60, 3026, 204)),
    ),
    2023: _DutchTariff(
        ((0, 0, 0), (1, 400, 2), (82, 564, 68), (106, 2196, 149), (148, 8454, 244), (165, 12602, 488)),
        73, 94.30, ((0, 0, 26), (34, 884, 91), (60, 3250, 217)),
    ),
    2024: _DutchTariff(
        ((0, 0, 0), (1, 440, 2), (80, 600, 76), (104, 2424, 167), (145, 9271, 274), (161, 13655, 549)),
        71, 106.07, ((0, 0, 28), (34, 952, 100), (60, 3552, 239)),
    ),
    2025: _DutchTariff(
        ((0, 667, 2), (79, 825, 79), (101, 2563, 173), (141, 9483, 284), (157, 14027, 568)), 70, 109.87
    ),
    2026: _DutchTariff(
        ((0, 687, 2), (77, 841, 82), (100, 2727, 181), (139, 9786, 297), (155, 14538, 594)), 69, 114.83
    ),
}  # fmt: skip
_NL_WLTP_FROM = 2021
# (meses desde, depreciación, más por cada mes empezado)
_NL_DEPRECIATION = (
    (0, 0.0, 12.0), (1, 12.0, 4.0), (3, 20.0, 3.5), (5, 27.0, 1.5), (9, 33.0, 1.0), (18, 42.0, 0.75),
    (30, 51.0, 0.5), (42, 57.0, 0.42), (54, 62.0, 0.42), (66, 67.0, 0.42), (78, 72.0, 0.25),
    (90, 75.0, 0.25), (102, 78.0, 0.25), (114, 81.0, 0.19),
)  # fmt: skip


def _dutch_gross(tariff: _DutchTariff, car: TaxedCar) -> float:
    table = tariff.regular
    if car.fuel == "plug-in-hybrid" and tariff.plug_in:
        table = tariff.plug_in
    start, base, per_gram = _bracket(table, car.co2_g_km)
    # El primer tramo se cuenta desde 0 g/km aunque los coches sin emisiones no paguen.
    tax = base + (car.co2_g_km - (0 if start == 1 else start)) * per_gram
    if car.fuel == "diesel":
        tax += max(car.co2_g_km - tariff.diesel_from, 0) * tariff.diesel_per_gram
    return tax


def netherlands(car: TaxedCar, today: date) -> float | None:
    """BPM: por CO₂, menos la depreciación de la tabla oficial.

    Se puede elegir la tarifa más baja entre la del año de matriculación y la actual.
    Solo se comparan tarifas con la misma forma de medir el CO₂ (NEDC hasta 2020).
    Antes de 2015 no hay tarifa cargada y el coche queda sin calcular.
    """
    if car.year not in _NL_TARIFFS or car.co2_g_km is None:
        return None
    last = _NL_WLTP_FROM - 1 if car.year < _NL_WLTP_FROM else today.year
    tariffs = [tariff for year, tariff in _NL_TARIFFS.items() if car.year <= year <= last]
    months = car.months_old(today)
    start, percent, per_month = _bracket(_NL_DEPRECIATION, months)
    depreciation = min(percent + (months - start) * per_month, 100.0)
    return min(_dutch_gross(tariff, car) for tariff in tariffs) * (1 - depreciation / 100)


# --- Italia ------------------------------------------------------------------


def italy(car: TaxedCar, today: date) -> float | None:
    """IPT: 150,81 € hasta 53 kW y 3,5119 €/kW por encima, con el recargo provincial.

    Casi todas las provincias aplican el recargo máximo, un 30 %. La ecotasa por CO₂
    solo alcanzó a las matriculaciones en Italia de 2019 a 2021.
    """
    if car.power_kw is None:
        return None
    return (150.81 if car.power_kw <= 53 else 3.5119 * car.power_kw) * 1.30
