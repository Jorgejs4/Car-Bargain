"""Traduce una búsqueda guardada en la web a filtros de `listings_query`.

La web guarda los parámetros de su dirección, siempre como texto. Los nombres son los
de `frontend/lib/filters.ts` (`parseHomeFilters`): si cambia uno, cambia el otro.
"""

import math

from app.core.config import settings

_TEXT = ("brand", "model", "variant", "region", "fuel", "transmission", "seller_type")
_NUMBERS = (
    "price_min", "price_max", "mileage_min", "mileage_max", "year_min", "year_max", "min_days_on_sale",
)  # fmt: skip


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def search_filters(params: dict) -> dict:
    """Filtros equivalentes; los parámetros vacíos o desconocidos se ignoran."""
    filters: dict = {name: str(params[name]) for name in _TEXT if params.get(name)}
    filters |= {name: n for name in _NUMBERS if (n := _number(params.get(name))) is not None}
    if str(params.get("price_dropped")).lower() == "true":
        filters["price_dropped"] = True
    minimum = _number(params.get("min_margin"))
    if params.get("gangas") != "no":
        filters["only_clean"] = True
        minimum = max(minimum or 0, settings.min_net_margin)
    if minimum is not None:
        filters["min_net_margin"] = minimum
    return filters
