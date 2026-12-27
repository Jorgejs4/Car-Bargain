"""Parser de coches.net: lee el estado que la página lleva incrustado.

coches.net es una SPA de React Router que incrusta sus datos en:

    window.__staticRouterHydrationData = JSON.parse("...")

El contenido es un string JS escapado: se decodifica primero el string y luego el
JSON. Dentro, `loaderData` tiene un bloque por ruta; el de una búsqueda trae
`initialResults` (`items`, `totalPages`, `totalResults`) y el de una ficha, `ad`.

Si falta ese estado, la página es un bloqueo ("Ups! Parece que algo no va bien...")
o el portal ha vuelto a cambiar de formato: en los dos casos se avisa con `ParseError`.
"""

import json
import re

_STATE = re.compile(r'window\.__staticRouterHydrationData = JSON\.parse\(("(?:[^"\\]|\\.)*")\)', re.DOTALL)


class ParseError(ValueError):
    """La respuesta no contiene datos de anuncios reconocibles."""


def has_state(html: str) -> bool:
    return _STATE.search(html) is not None


def route_data(html: str, key: str) -> dict:
    """Bloque de `loaderData` que contiene `key`."""
    found = _STATE.search(html)
    if found is None:
        raise ParseError("Página sin los datos de coches.net (bloqueo anti-bot o cambio de formato)")
    state = json.loads(json.loads(found[1]))
    for route in (state.get("loaderData") or {}).values():
        if isinstance(route, dict) and key in route:
            return route
    raise ParseError(f"Los datos de coches.net no traen «{key}»: ha cambiado el formato")


class CochesNetParser:
    """Extrae registros raw de un HTML de búsqueda o de un estado ya parseado."""

    def parse(self, raw: str | dict) -> list[dict]:
        state = raw if isinstance(raw, dict) else route_data(raw, "initialResults")
        items = (state.get("initialResults") or {}).get("items")
        return [item for item in items or [] if isinstance(item, dict)]
