"""Lo que cuesta revender un coche en España según quién lo compra.

El margen bruto (venta - compra - importación) no es lo que se gana. Por debajo de
`settings.min_net_margin` de margen neto no hay oportunidad. Cada perfil de comprador
tiene sus impuestos:

- `particular`: no repercute IVA ni responde de la garantía legal de un profesional. Si
  compra a otro particular paga ITP, y por lo que gane, IRPF. Revender de forma habitual
  es una actividad económica: entonces ya no es este perfil.
- `professional`: autónomo o compraventa con NIF-IVA. Paga IVA al revender.
- `professional_no_vat_id`: autónomo o compraventa sin NIF-IVA.

El IVA de un profesional sigue el régimen especial de bienes usados (REBU, Ley 37/1992,
arts. 135 a 139): sobre la diferencia entre venta y compra. Si un vendedor extranjero
factura en régimen general no se puede aplicar (DGT V1919-23) y se paga sobre toda la
venta; con NIF-IVA se compra a cambio sin el IVA de origen. Los anuncios no dicen en qué
régimen está cada vendedor, así que se supone el peor de los dos.

El margen de un profesional es antes del IRPF o del impuesto de sociedades. Preparación,
garantía y publicidad son importes orientativos. El ITP depende de la comunidad autónoma
(del 3 al 8 %): se usa el 4 %.
"""

from dataclasses import asdict, dataclass
from datetime import datetime, timezone

PARTICULAR = "particular"
PROFESSIONAL = "professional"
PROFESSIONAL_NO_VAT_ID = "professional_no_vat_id"
BUYERS = (PARTICULAR, PROFESSIONAL, PROFESSIONAL_NO_VAT_ID)

# IVA general de cada país de origen, según Your Europe (revisado el 13 de julio de 2026).
ORIGIN_VAT = {"DE": 0.19, "FR": 0.20, "IT": 0.22, "NL": 0.21, "BE": 0.21, "AT": 0.20, "LU": 0.17}


@dataclass(frozen=True)
class ResaleRules:
    version: str
    vat_rate: float
    transfer_tax_rate: float  # ITP al comprar a un particular
    income_tax_rate: float  # primer tramo del ahorro del IRPF
    preparation: float  # limpieza, revisión y puesta a punto
    warranty: float  # reserva media para averías durante la garantía legal
    selling: float  # anuncios y cambio de titularidad


_RULES: dict[int, ResaleRules] = {
    2026: ResaleRules(
        version="ES_2026",
        vat_rate=0.21,
        transfer_tax_rate=0.04,
        income_tax_rate=0.19,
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
    transfer_tax: float
    income_tax: float
    vat_refund: float  # IVA de origen que no se paga al comprar con NIF-IVA
    rules_version: str

    @property
    def total(self) -> float:
        return round(
            self.vat + self.preparation + self.warranty + self.selling
            + self.transfer_tax + self.income_tax - self.vat_refund,
            2,
        )  # fmt: skip

    def as_dict(self) -> dict:
        return asdict(self) | {"total": self.total}


def current_rules() -> ResaleRules:
    """Las del año en curso o, si aún no se han revisado, las últimas."""
    return _RULES[min(datetime.now(timezone.utc).year, max(_RULES))]


def estimate_resale(
    *,
    sale_price: float,
    purchase_price: float,
    buyer: str = PROFESSIONAL,
    country: str = "ES",
    private_seller: bool = False,
    import_cost: float = 0.0,
) -> ResaleCosts:
    """Costes, además de la compra y la importación, de comprar y vender en España."""
    rules = current_rules()
    vat_share = rules.vat_rate / (1 + rules.vat_rate)
    on_margin = max(sale_price - purchase_price, 0.0) * vat_share
    # Solo un profesional extranjero puede estar en régimen general de otro país.
    origin_vat = None if private_seller else ORIGIN_VAT.get(country)

    def costs(*, vat=0.0, warranty=rules.warranty, transfer_tax=0.0, income_tax=0.0, vat_refund=0.0):
        return ResaleCosts(
            vat=round(vat, 2),
            preparation=rules.preparation,
            warranty=warranty,
            selling=rules.selling,
            transfer_tax=round(transfer_tax, 2),
            income_tax=round(income_tax, 2),
            vat_refund=round(vat_refund, 2),
            rules_version=rules.version,
        )

    if buyer == PARTICULAR:
        transfer_tax = purchase_price * rules.transfer_tax_rate if private_seller else 0.0
        # En la ganancia se descuentan la compra, sus impuestos y los gastos de vender.
        gain = sale_price - purchase_price - import_cost - transfer_tax - rules.selling
        return costs(
            warranty=0.0, transfer_tax=transfer_tax, income_tax=max(gain, 0.0) * rules.income_tax_rate
        )
    margin_scheme = costs(vat=on_margin)
    if origin_vat is None:
        return margin_scheme
    refund = purchase_price - purchase_price / (1 + origin_vat) if buyer == PROFESSIONAL else 0.0
    general = costs(vat=sale_price * vat_share, vat_refund=refund)
    return max(margin_scheme, general, key=lambda c: c.total)
