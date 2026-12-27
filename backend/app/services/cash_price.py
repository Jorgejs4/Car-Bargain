"""Precio al contado de los anuncios que publican el financiado.

AutoScout24 enseña como precio el que exige financiar y deja el de contado, más alto,
en el texto del vendedor. El coche se compra y se compara al contado: ese es el precio
que se guarda, y el publicado queda en `financed_price`.
"""

import re
from decimal import Decimal

from scrapers.base.models import NormalizedListing

_CASH_RE = re.compile(
    r"precio\s+(?:especial\s+)?(?:(?:de|al|a|en)\s+)?contado\s*[:=-]?\s*(\d{1,3}(?:[. ]\d{3})+|\d{3,7})(?!\d)",
    re.IGNORECASE,
)
# En 1.104 anuncios reales el contado costaba como mucho un 23 % más: por encima
# de esto el número es otra cosa.
_MAX_SURCHARGE = 1.5


def cash_price(text: str | None, listed: float) -> float | None:
    """El precio al contado que declara el texto, si es mayor que el publicado."""
    match = _CASH_RE.search(text or "")
    if match is None:
        return None
    price = float(re.sub(r"\D", "", match.group(1)))
    return price if listed < price <= listed * _MAX_SURCHARGE else None


def with_cash_price(nl: NormalizedListing) -> NormalizedListing:
    """El anuncio con su precio al contado. Repetirlo no cambia nada."""
    listed = nl.financed_price or nl.price
    cash = cash_price(nl.description, listed)
    return nl.model_copy(
        update={"price": cash or listed, "financed_price": listed if cash else None}
    )


def financed_price(raw_data: dict | None) -> float | None:
    return (raw_data or {}).get("financed_price")


def listed_price(price: Decimal | float, raw_data: dict | None) -> float:
    """El precio que enseña el portal, sea o no el de contado."""
    return float(financed_price(raw_data) or price)


def cash_history(snapshots: list) -> list[Decimal | None]:
    """Precios de una serie, de antiguo a nuevo, sin el salto de descubrir el contado."""
    prices: list[Decimal | None] = []
    surcharge, following = Decimal(0), None
    for snapshot in reversed(snapshots):
        if financed_price(snapshot.raw_data) is not None:
            surcharge = Decimal(0)
        elif following is not None and following.price is not None:
            surcharge += newly_found_surcharge(
                snapshot.raw_data, following.price, financed_price(following.raw_data)
            )
        prices.append(snapshot.price + surcharge if snapshot.price is not None else None)
        following = snapshot
    return prices[::-1]


def newly_found_surcharge(
    prev_raw: dict | None, price: Decimal | float, financed: float | None
) -> Decimal:
    """Lo que hay que sumar a los precios guardados antes de conocer el de contado.

    Leer por primera vez el contado no es una subida del vendedor.
    """
    if financed is None or financed_price(prev_raw) is not None:
        return Decimal(0)
    return Decimal(str(price)) - Decimal(str(financed))
