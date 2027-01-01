"""Motor de costes de importación entre países (Fase 7).

Calcula lo que cuesta llevar un coche usado de un país de la UE a otro:
transporte, impuesto de matriculación, inspección y gestión.

Las reglas están versionadas por país de destino y año. Los impuestos están en
`registration_taxes.py`. Si a un coche le falta un dato que el impuesto del destino
necesita, no hay estimación (`None`) y tampoco margen: no se inventa. Los países sin
reglas (Bélgica, Austria, Luxemburgo...) solo informan del valor de mercado.

Son estimaciones orientativas, no asesoramiento fiscal.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timezone

from app.engines.registration_taxes import (
    TaxedCar,
    france,
    germany,
    italy,
    netherlands,
    spain,
)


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
    rules_version: str  # p. ej. "ES_2027"


@dataclass(frozen=True)
class DestinationRules:
    tax: Callable[[TaxedCar, date], float | None]
    inspection: float
    fees: float


# Inspección y gestión son importes orientativos. En Francia, la gestión incluye la
# tasa regional del permiso de circulación; en Italia, ACI, Motorizzazione y timbres.
_SPAIN = DestinationRules(tax=spain, inspection=150.0, fees=100.0)
_GERMANY = DestinationRules(tax=germany, inspection=150.0, fees=100.0)
_FRANCE = DestinationRules(tax=france, inspection=100.0, fees=450.0)
_ITALY = DestinationRules(tax=italy, inspection=100.0, fees=100.0)
_NETHERLANDS = DestinationRules(tax=netherlands, inspection=150.0, fees=100.0)

# Cada año se revisa la ley de cada país y se añade su línea. Para 2027 se leyeron las
# normas vigentes el 27 de diciembre de 2026: los impuestos de un coche usado de
# Francia y Países Bajos dependen de su año de matriculación, y esos baremos ya están
# publicados. Los de coches matriculados en 2027 faltan: esos quedan sin calcular.
_RULES: dict[tuple[str, int], DestinationRules] = {
    (country, year): rules
    for year in (2026, 2027)
    for country, rules in {
        "ES": _SPAIN,
        "DE": _GERMANY,
        "FR": _FRANCE,
        "IT": _ITALY,
        "NL": _NETHERLANDS,
    }.items()
}
LAST_REVIEWED_YEAR = max(year for _, year in _RULES)

# Transporte orientativo entre cada par de países, igual en los dos sentidos.
_TRANSPORT = {
    frozenset(pair.split("-")): cost
    for pair, cost in {
        "ES-DE": 800.0, "ES-FR": 600.0, "ES-IT": 900.0, "ES-NL": 1000.0, "ES-BE": 900.0,
        "ES-AT": 1100.0, "ES-LU": 950.0, "ES-PT": 400.0,
        "DE-FR": 600.0, "DE-IT": 700.0, "DE-NL": 400.0, "DE-BE": 400.0, "DE-AT": 450.0, "DE-LU": 400.0,
        "FR-IT": 650.0, "FR-NL": 550.0, "FR-BE": 450.0, "FR-AT": 750.0, "FR-LU": 450.0,
        "IT-NL": 850.0, "IT-BE": 850.0, "IT-AT": 550.0, "IT-LU": 750.0,
        "NL-BE": 300.0, "NL-AT": 700.0, "NL-LU": 400.0,
    }.items()
}  # fmt: skip
_DEFAULT_TRANSPORT = 1000.0


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _rules_year(today: date) -> int:
    """Año de las reglas: el actual o, si aún no se ha revisado, el último revisado."""
    return min(today.year, LAST_REVIEWED_YEAR)


def rules_outdated(today: date | None = None) -> bool:
    """True si ha empezado un año cuyas leyes nadie ha revisado todavía."""
    return (today or _today()).year > LAST_REVIEWED_YEAR


def supported_destinations(today: date | None = None) -> frozenset[str]:
    """Países de destino con impuestos modelados."""
    year = _rules_year(today or _today())
    return frozenset(country for country, rules_year in _RULES if rules_year == year)


def estimate_import(
    *,
    source_country: str,
    target_country: str,
    price_eur: float,
    co2_g_km: float | None = None,
    fuel: str | None = None,
    year: int | None = None,
    power_kw: float | None = None,
    weight_kg: float | None = None,
    region: str = "",
    today: date | None = None,
) -> ImportEstimate | None:
    """Coste de importar un coche a `target_country`; `None` si falta un dato."""
    source, target = source_country.upper(), target_country.upper()
    today = today or _today()
    rules_year = _rules_year(today)
    rules = _RULES.get((target, rules_year))
    if rules is None:
        raise ValueError(f"Sin reglas de importación para {target} {rules_year}")
    if co2_g_km is None and fuel == "electric":
        co2_g_km = 0.0

    if source == target:
        transport = tax = inspection = fees = 0.0
    else:
        car = TaxedCar(
            price=price_eur, year=year, co2_g_km=co2_g_km, fuel=fuel, power_kw=power_kw, weight_kg=weight_kg,
            region=region,
        )
        tax = rules.tax(car, today)
        if tax is None:
            return None
        tax = round(tax, 2)
        transport = _TRANSPORT.get(frozenset((source, target)), _DEFAULT_TRANSPORT)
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
        rules_version=f"{target}_{rules_year}",
    )
