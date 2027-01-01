"""¿Se puede comprar de verdad lo que anuncia una ficha? Solo reglas, sin modelos de IA.

- `falsa`: el anuncio ya no existe, o los km no describen el coche (motor cambiado).
- `dudosa`: existe, pero declara una avería, un accidente o un daño reparado.
- `real`: nada de lo anterior. No dice nada sobre si el precio de venta estimado es bueno.
"""

from scrapers.base.condition import extract_condition_signals, languages_for_country

REAL, DOUBTFUL, FAKE = "real", "dudosa", "falsa"


def check_offer(*, detail: dict | None, title: str | None, country: str | None) -> tuple[str, list[str]]:
    """Veredicto y motivos. `detail` es lo que devuelve la ficha; `None` si ya no existe."""
    if detail is None or detail.get("active") is False:
        return FAKE, ["gone"]
    text = "\n".join(p for p in (title, detail.get("description"), detail.get("seller_comment")) if p)
    problems = extract_condition_signals(
        text,
        lang=languages_for_country(country),
        title=title,
        description=detail.get("description"),
        declared=detail.get("declared"),
    )["problem_types"]
    if "engine_replaced" in problems:
        return FAKE, problems
    return (DOUBTFUL, problems) if problems else (REAL, [])
