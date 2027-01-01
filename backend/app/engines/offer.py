"""Lo que hace falta para calcular cuánto pagar como máximo por un coche.

La cuenta la hace la web, para que al cambiar un gasto el resultado salga al momento:

    neto = venta - compra - importación - IVA(venta - compra) - gastos de reventa

Aquí solo salen los importes y tipos de partida, de los mismos motores que calculan
las oportunidades.
"""

from app.core.config import settings
from app.engines.import_costs import estimate_import
from app.engines.resale_costs import current_rules

# El impuesto español es un porcentaje de la compra: se pide sobre un precio grande
# para que el redondeo a céntimos no altere el tipo.
_RATE_BASE = 100_000.0

# IVA general de cada país de origen, según Your Europe (revisado el 13 de julio de 2026):
# es lo que un profesional con NIF-IVA deja de pagar si el vendedor factura en régimen general.
_ORIGIN_VAT = {"DE": 0.19, "FR": 0.20, "IT": 0.22, "NL": 0.21, "BE": 0.21, "AT": 0.20, "LU": 0.17}


def offer_terms(
    *, sale_price: float | None, country: str, co2_g_km: float | None, fuel: str | None, year: int | None
) -> dict:
    """Precio de venta en España y costes de traer y revender un coche de `country`."""
    imported = estimate_import(
        source_country=country,
        target_country="ES",
        price_eur=_RATE_BASE,
        co2_g_km=co2_g_km,
        fuel=fuel,
        year=year,
    )
    resale = current_rules()
    return {
        "country": imported.source_country,
        "sale_price": sale_price,
        "target_profit": settings.min_net_margin,
        "registration_tax_rate": round(imported.registration_tax / _RATE_BASE, 6),
        "vat_rate": resale.vat_rate,
        # None: el régimen del vendedor no cambia la cuenta (compra en España) o no se conoce.
        "origin_vat_rate": _ORIGIN_VAT.get(imported.source_country),
        "costs": {
            "transport": imported.transport_cost,
            "inspection": imported.itv_inspection,
            "fees": imported.registration_fees,
            "preparation": resale.preparation,
            "warranty": resale.warranty,
            "selling": resale.selling,
        },
    }
