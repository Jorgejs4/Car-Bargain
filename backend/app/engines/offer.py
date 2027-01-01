"""Lo que hace falta para calcular cuánto pagar como máximo por un coche.

La cuenta la hace la web, para que al cambiar un gasto el resultado salga al momento:

    neto = venta - compra - importación - impuestos del comprador - gastos de reventa

Aquí solo salen los importes y tipos de partida, de los mismos motores que calculan
las oportunidades.
"""

from app.core.config import settings
from app.engines.import_costs import estimate_import
from app.engines.resale_costs import (
    ORIGIN_VAT,
    TRANSFER_TAX,
    current_rules,
    transfer_tax_rate,
)

# El impuesto español es un porcentaje de la compra: se pide sobre un precio grande
# para que el redondeo a céntimos no altere el tipo.
_RATE_BASE = 100_000.0

def offer_terms(
    *, sale_price: float | None, country: str, co2_g_km: float | None, fuel: str | None, year: int | None,
    seller_fees: float = 0.0,
) -> dict:
    """Precio de venta en España y costes de traer y revender un coche de `country`."""
    def estimate(region: str):
        return estimate_import(
            region=region,
            source_country=country,
            target_country="ES",
            price_eur=_RATE_BASE,
            co2_g_km=co2_g_km,
            fuel=fuel,
            year=year,
        )

    def registration_rate(region: str) -> float:
        return round(estimate(region).registration_tax / _RATE_BASE, 6)

    imported = estimate(settings.buyer_region)
    resale = current_rules()
    return {
        "country": imported.source_country,
        "sale_price": sale_price,
        "seller_fees": seller_fees,
        "target_profit": settings.min_net_margin,
        "registration_tax_rate": round(imported.registration_tax / _RATE_BASE, 6),
        "vat_rate": resale.vat_rate,
        "transfer_tax_rate": transfer_tax_rate(settings.buyer_region),
        "region": settings.buyer_region,
        "regions": [
            {
                "code": code,
                "name": name,
                "rate": rate,
                "official": official,
                "registration_tax_rate": registration_rate(code),
            }
            for code, (name, rate, official) in TRANSFER_TAX.items()
        ],
        "income_tax_scale": resale.income_tax_scale,
        "buyer": settings.buyer_profile,
        # None: el régimen del vendedor no cambia la cuenta (compra en España) o no se conoce.
        "origin_vat_rate": ORIGIN_VAT.get(imported.source_country),
        "costs": {
            "transport": imported.transport_cost,
            "inspection": imported.itv_inspection,
            "fees": imported.registration_fees,
            "preparation": resale.preparation,
            "warranty": resale.warranty,
            "selling": resale.selling,
        },
    }
