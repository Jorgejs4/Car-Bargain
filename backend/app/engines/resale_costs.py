"""Lo que cuesta revender un coche en España y cuándo merece la pena.

El margen bruto (venta - compra - importación) no es lo que se gana: el revendedor
paga IVA por él, prepara el coche y responde de la garantía legal. El margen neto
descuenta esos costes; por debajo de `settings.min_net_margin` no hay oportunidad.

Las reglas de España están versionadas por año. El IVA sigue el régimen especial de
bienes usados (REBU, Ley 37/1992, arts. 135 a 139): se paga sobre la diferencia
entre venta y compra, sin descontar transporte ni trámites. Preparación, garantía y
publicidad son importes orientativos.
"""

from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class ResaleRules:
    version: str
    vat_rate: float
    preparation: float  # limpieza, revisión y puesta a punto
    warranty: float  # reserva media para averías durante la garantía legal
    selling: float  # anuncios y cambio de titularidad


_RULES: dict[int, ResaleRules] = {
    2026: ResaleRules(
        version="ES_2026",
        vat_rate=0.21,
        preparation=250.0,
        warranty=350.0,
        selling=150.0,
    ),
}


@dataclass(frozen=True, slots=True)
class ResaleCosts:
    vat: float
    preparation: float
    warranty: float
    selling: float
    rules_version: str

    @property
    def total(self) -> float:
        return round(self.vat + self.preparation + self.warranty + self.selling, 2)

    def as_dict(self) -> dict:
        return {
            "vat": self.vat,
            "preparation": self.preparation,
            "warranty": self.warranty,
            "selling": self.selling,
            "total": self.total,
            "rules_version": self.rules_version,
        }


def current_rules() -> ResaleRules:
    """Las del año en curso o, si aún no se han revisado, las últimas."""
    return _RULES[min(datetime.now(timezone.utc).year, max(_RULES))]


def estimate_resale(*, sale_price: float, purchase_price: float) -> ResaleCosts:
    """Costes de vender en España un coche comprado por `purchase_price`."""
    rules = current_rules()
    profit = max(sale_price - purchase_price, 0.0)
    return ResaleCosts(
        vat=round(profit * rules.vat_rate / (1 + rules.vat_rate), 2),
        preparation=rules.preparation,
        warranty=rules.warranty,
        selling=rules.selling,
        rules_version=rules.version,
    )
