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
garantía y publicidad son importes orientativos.

El ITP es el tipo general de la comunidad de quien compra (`TRANSFER_TAX`). No se modelan
las cuotas fijas de coches viejos ni los tipos especiales por potencia o etiqueta, ni que
Hacienda use su tabla de valores si supera al precio. El IRPF es la escala del ahorro,
suponiendo que no hay otras ganancias del ahorro ese año.
"""

from dataclasses import asdict, dataclass
from datetime import datetime, timezone

PARTICULAR = "particular"
PROFESSIONAL = "professional"
PROFESSIONAL_NO_VAT_ID = "professional_no_vat_id"
BUYERS = (PARTICULAR, PROFESSIONAL, PROFESSIONAL_NO_VAT_ID)

# IVA general de cada país de origen, según Your Europe (revisado el 13 de julio de 2026).
ORIGIN_VAT = {"DE": 0.19, "FR": 0.20, "IT": 0.22, "NL": 0.21, "BE": 0.21, "AT": 0.20, "LU": 0.17}


# Tipo general de ITP de un coche usado por comunidad: (nombre, tipo, visto en fuente
# oficial). Fuentes, consultadas el 1 de enero de 2027: Hacienda, «Tributación autonómica.
# Medidas 2026», capítulo I (pp. 24-29), y las páginas de Madrid, Aragón, Andalucía y
# Murcia sobre compraventa de vehículos. Las no vistas usan el tipo estatal, el 4 %.
TRANSFER_TAX: dict[str, tuple[str, float, bool]] = {
    "AN": ("Andalucía", 0.04, True),
    "AR": ("Aragón", 0.04, True),
    "AS": ("Asturias", 0.04, True),
    "IB": ("Illes Balears", 0.04, False),
    "CN": ("Canarias", 0.055, True),
    "CB": ("Cantabria", 0.06, True),
    "CM": ("Castilla-La Mancha", 0.06, True),
    "CL": ("Castilla y León", 0.05, True),
    "CT": ("Cataluña", 0.05, True),
    "CE": ("Ceuta", 0.04, False),
    "VC": ("Comunitat Valenciana", 0.06, True),
    "EX": ("Extremadura", 0.06, True),
    "GA": ("Galicia", 0.08, True),
    "RI": ("La Rioja", 0.04, True),
    "MD": ("Madrid", 0.04, True),
    "ML": ("Melilla", 0.04, False),
    "MC": ("Murcia", 0.04, True),
    "NC": ("Navarra", 0.04, False),
    "PV": ("País Vasco", 0.04, False),
}
STATE_TRANSFER_TAX = 0.04


@dataclass(frozen=True)
class ResaleRules:
    version: str
    vat_rate: float
    # Escala del ahorro del IRPF: (hasta cuánto, tipo); el último tramo no tiene tope.
    income_tax_scale: tuple[tuple[float | None, float], ...]
    preparation: float  # limpieza, revisión y puesta a punto
    warranty: float  # reserva media para averías durante la garantía legal
    selling: float  # anuncios y cambio de titularidad


_RULES: dict[int, ResaleRules] = {
    2026: ResaleRules(
        version="ES_2026_2",
        vat_rate=0.21,
        # AEAT, Manual del modelo 100 de 2025, apartado 8.4.4 (estatal más autonómica).
        income_tax_scale=(
            (6_000.0, 0.19), (50_000.0, 0.21), (200_000.0, 0.23), (300_000.0, 0.27), (None, 0.30),
        ),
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


def transfer_tax_rate(region: str) -> float:
    """ITP de la comunidad; sin comunidad, el tipo estatal."""
    return TRANSFER_TAX[region][1] if region in TRANSFER_TAX else STATE_TRANSFER_TAX


def income_tax_on(gain: float, scale: tuple[tuple[float | None, float], ...]) -> float:
    tax, lower = 0.0, 0.0
    for upper, rate in scale:
        top = gain if upper is None else min(gain, upper)
        tax += max(top - lower, 0.0) * rate
        lower = upper or lower
    return tax


def estimate_resale(
    *,
    sale_price: float,
    purchase_price: float,
    buyer: str = PROFESSIONAL,
    country: str = "ES",
    private_seller: bool = False,
    import_cost: float = 0.0,
    region: str = "",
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
        transfer_tax = purchase_price * transfer_tax_rate(region) if private_seller else 0.0
        # En la ganancia se descuentan la compra, sus impuestos y los gastos de vender.
        gain = sale_price - purchase_price - import_cost - transfer_tax - rules.selling
        return costs(
            warranty=0.0, transfer_tax=transfer_tax,
            income_tax=income_tax_on(gain, rules.income_tax_scale),
        )
    margin_scheme = costs(vat=on_margin)
    if origin_vat is None:
        return margin_scheme
    refund = purchase_price - purchase_price / (1 + origin_vat) if buyer == PROFESSIONAL else 0.0
    general = costs(vat=sale_price * vat_share, vat_refund=refund)
    return max(margin_scheme, general, key=lambda c: c.total)
