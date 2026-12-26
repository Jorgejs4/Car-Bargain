"""Motor de costes de importación entre países (Fase 7).

Calcula lo que cuesta llevar un coche usado de un país de la UE a otro:
transporte, impuesto de matriculación, inspección y gestión.

Las reglas están versionadas por país de destino y año. Solo se ofrecen
destinos cuyo impuesto está modelado (`supported_destinations`); para el resto
se informa del valor de mercado, pero no se publica un margen que ignoraría
impuestos altos (malus en Francia, BPM en Países Bajos, NoVA en Austria...).

Son estimaciones orientativas, no asesoramiento fiscal.
"""

from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class ImportEstimate:
    """Desglose de costes estimados para importar un coche."""

    source_country: str
    target_country: str
    transport_cost: float
    registration_tax: float  # IEDMT en España
    itv_inspection: float
    registration_fees: float
    total_import_cost: float  # suma de todos los costes
    taxable_base: float  # valor sobre el que se aplica el impuesto
    co2_g_km: float | None
    rules_version: str  # p. ej. "ES_2026"


@dataclass(frozen=True)
class DestinationRules:
    version: str
    tax_rate: Callable[[float | None], float]
    transport: dict[str, float]
    default_transport: float
    inspection: float
    fees: float


def _spain_tax_rate(co2_g_km: float | None) -> float:
    """Tipo estatal del IEDMT por CO₂ (algunas comunidades aplican recargo).

    Tramos de la AEAT: hasta 120 g/km exento; más de 120 y menos de 160, 4,75 %;
    desde 160 y menos de 200, 9,75 %; desde 200, 14,75 %. Sin dato de CO₂ se
    toma el tipo máximo para no prometer un margen que quizá no exista.
    """
    if co2_g_km is None or co2_g_km >= 200:
        return 0.1475
    if co2_g_km >= 160:
        return 0.0975
    if co2_g_km > 120:
        return 0.0475
    return 0.0


# Transporte, inspección y gestión son importes orientativos.
_RULES: dict[tuple[str, int], DestinationRules] = {
    ("ES", 2026): DestinationRules(
        version="ES_2026",
        tax_rate=_spain_tax_rate,
        transport={
            "DE": 800.0,
            "FR": 600.0,
            "IT": 900.0,
            "NL": 1000.0,
            "BE": 900.0,
            "AT": 1100.0,
            "LU": 950.0,
            "PT": 400.0,
        },
        default_transport=1000.0,
        inspection=150.0,
        fees=100.0,
    ),
    # Alemania no tiene impuesto de matriculación, solo tasas.
    ("DE", 2026): DestinationRules(
        version="DE_2026",
        tax_rate=lambda _co2: 0.0,
        transport={"ES": 800.0},
        default_transport=800.0,
        inspection=150.0,
        fees=100.0,
    ),
}


def supported_destinations(rules_year: int = 2026) -> frozenset[str]:
    """Países de destino con impuestos modelados."""
    return frozenset(country for country, year in _RULES if year == rules_year)


def estimate_import(
    *,
    source_country: str,
    target_country: str,
    price_eur: float,
    co2_g_km: float | None = None,
    fuel: str | None = None,
    rules_year: int = 2026,
) -> ImportEstimate:
    """Coste de importar un coche a `target_country`."""
    source, target = source_country.upper(), target_country.upper()
    rules = _RULES.get((target, rules_year))
    if rules is None:
        raise ValueError(f"Sin reglas de importación para {target} {rules_year}")
    if co2_g_km is None and fuel == "electric":
        co2_g_km = 0.0

    if source == target:
        transport = tax = inspection = fees = 0.0
    else:
        transport = rules.transport.get(source, rules.default_transport)
        # Se usa el precio de compra como valor de mercado. Hacienda puede
        # aplicar sus tablas si dan un valor superior.
        tax = round(price_eur * rules.tax_rate(co2_g_km), 2)
        inspection, fees = rules.inspection, rules.fees

    return ImportEstimate(
        source_country=source,
        target_country=target,
        transport_cost=transport,
        registration_tax=tax,
        itv_inspection=inspection,
        registration_fees=fees,
        total_import_cost=round(transport + tax + inspection + fees, 2),
        taxable_base=price_eur,
        co2_g_km=co2_g_km,
        rules_version=rules.version,
    )
