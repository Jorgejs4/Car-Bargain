"""Censo del mercado: qué modelos existen, cuántos hay y cuáles merece la pena seguir.

Nadie escribe los modelos: los da el portal. La página de cada marca trae todas las marcas y
sus modelos, del más anunciado al que menos. El censo los recorre poco a poco, pregunta cuántos
hay en España y fuera, y lo guarda en Redis. Con eso y con lo que ya han dado de sí los
modelos seguidos se elige a cuáles dedicar las búsquedas a fondo.

No se guardan los anuncios de todo el mercado: son más de dos millones y el plan gratuito de
la base de datos da para unos 60.000.
"""

import json
import logging
import time
from collections.abc import Callable, Iterable

import redis
from scrapers.autoscout24.scraper import AutoScout24Scraper

logger = logging.getLogger(__name__)

_KEY = "market:census"  # "audi" o "audi/a3" -> {"at", "spain", "abroad"}
_BRANDS_KEY = "market:brands"
_DOOR = "volkswagen"  # cualquier marca sirve: su página trae la lista de todas
_FRESH_SECONDS = 30 * 86_400
# Los modelos vienen por popularidad: tras varios seguidos con pocos coches, los demás sobran.
_MISSES = 3
# Oferta fuera a partir de la cual ya no se lee todo lo nuevo entre dos turnos del modelo.
_ENOUGH_ABROAD = 8_000
# Coches vistos que hacen falta para fiarse del porcentaje de oportunidades de un modelo.
_TRUST = 200
# Ventaja de los que ya se siguen: cambiar por una diferencia mínima tira lo aprendido.
_STAY = 1.25

Census = dict[str, dict]


def load(client: redis.Redis) -> Census:
    return {key.decode(): json.loads(value) for key, value in client.hgetall(_KEY).items()}


def advance(
    client: redis.Redis, scraper: AutoScout24Scraper, *, requests: int, min_spain: int
) -> int:
    """Sigue el censo donde se quedó, con `requests` consultas como mucho. Guarda cada marca."""
    census, now, used = load(client), time.time(), 0

    def fresh(key: str) -> bool:
        return now - census.get(key, {}).get("at", 0) < _FRESH_SECONDS

    def note(key: str, **counts: int) -> None:
        census[key] = {"at": now, **counts}
        client.hset(_KEY, key, json.dumps(census[key]))

    saved = client.get(_BRANDS_KEY)
    brands = json.loads(saved) if saved else [_DOOR]
    done: set[str] = set()
    while used < requests:
        # Las nunca vistas, en el orden del portal; después, las más antiguas.
        pending = [b for b in brands if b not in done and not fresh(b)]
        if not pending:
            break
        brand = min(pending, key=lambda b: census.get(b, {}).get("at", 0))
        done.add(brand)
        page = scraper.brand_page(brand)
        used += 1
        if page is None:  # el portal no tiene página de esa marca
            note(brand, spain=0)
            continue
        if page.brands and page.brands != brands:
            brands = page.brands
            client.set(_BRANDS_KEY, json.dumps(brands))
        misses = 0
        for model in page.models if page.total >= min_spain else []:
            if fresh(model):
                spain = census[model]["spain"]
            elif used >= requests:
                return used  # la marca queda pendiente: se retoma en el turno siguiente
            else:
                spain = scraper.count(model, abroad=False)
                enough = spain >= min_spain
                note(model, spain=spain, abroad=scraper.count(model, abroad=True) if enough else 0)
                used += 1 + enough
            misses = 0 if spain >= min_spain else misses + 1
            if misses == _MISSES:
                break
        note(brand, spain=page.total)
    return used


def choose(
    census: Census,
    results: dict[tuple, tuple[int, int]],
    key: Callable[[str], tuple],
    *,
    size: int,
    min_spain: int,
    following: Iterable[str] = (),
) -> list[str]:
    """Los modelos que más oportunidades prometen, el mejor primero.

    Hacen falta bastantes en España para aprender por cuánto se vende. Entre esos cuentan la
    oferta fuera y la parte de coches que ha sido oportunidad (`results`: oportunidades y
    coches vistos). Uno sin datos parte de la media.
    """
    following = set(following)
    found, seen = (sum(r[i] for r in results.values()) for i in (0, 1))
    average = (found + 1) / (seen + _TRUST)

    def promise(model: str) -> float:
        good, total = results.get(key(model), (0, 0))
        rate = (good + average * _TRUST) / (total + _TRUST)
        return min(census[model]["abroad"], _ENOUGH_ABROAD) * rate * (_STAY if model in following else 1)

    enough = [m for m, entry in census.items() if "/" in m and entry["spain"] >= min_spain]
    return sorted(enough, key=lambda m: (-promise(m), -census[m]["spain"], m))[:size]
