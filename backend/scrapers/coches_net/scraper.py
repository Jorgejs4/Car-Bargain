"""Scraper de coches.net (ES): fetch del SRP → parser → mapper.

coches.net responde 200 a peticiones HTTP simples (verificado en vivo 2026-12), pero
a veces devuelve una página de bloqueo sin datos. El scraper la detecta y para.

Se busca por modelo con las páginas públicas `/{marca}/{modelo}/segunda-mano/`. Su
`robots.txt` permite esas rutas y su paginación hasta la 6; los filtros por parámetros
(precio, año, orden) y las páginas siguientes no, y no se usan.
"""

import logging
import time
from collections.abc import Callable

import httpx

from scrapers.base.interfaces import BaseMapper, BaseParser, BaseScraper
from scrapers.base.models import NormalizedListing
from scrapers.coches_net.mapper import CochesNetMapper
from scrapers.coches_net.parser import CochesNetParser, ParseError

logger = logging.getLogger(__name__)

BASE_URL = "https://www.coches.net"
SEARCH_URL = f"{BASE_URL}/segunda-mano/"

MAX_PAGE = 6  # lo que permite robots.txt
_PAGE_SIZE = 30  # las páginas llenas traen unos 35 anuncios
_DELAY_SECONDS = 20.0  # con 5 s bloqueó tras cinco páginas (diciembre de 2026)

_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


class CochesNetScraper(BaseScraper):
    """Orquesta la recolección de anuncios de coches.net."""

    source = "coches_net"

    def __init__(
        self,
        parser: BaseParser | None = None,
        mapper: BaseMapper | None = None,
        *,
        client: httpx.Client | None = None,
        proxy: str | None = None,
        timeout: float = 30.0,
        delay: float = _DELAY_SECONDS,
    ) -> None:
        super().__init__(parser or CochesNetParser(), mapper or CochesNetMapper())
        if client is None:
            from app.core.config import settings

            proxy = proxy or settings.scraper_proxy or None
            client = httpx.Client(
                headers=dict(_DEFAULT_HEADERS),
                timeout=timeout,
                follow_redirects=True,
                proxy=proxy,
            )
        self._client = client
        self._delay = delay

    @staticmethod
    def _build_url(page: int, model: str | None = None) -> str:
        url = f"{BASE_URL}/{model}/segunda-mano/" if model else SEARCH_URL
        return url if page <= 1 else f"{url}?pg={page}"

    def _fetch(self, url: str) -> str:
        response = self._client.get(url)
        if response.status_code == 403:
            raise RuntimeError("coches.net bloqueó la petición (403).")
        response.raise_for_status()
        return response.text

    def run(
        self,
        max_pages: int = 1,
        on_page: Callable[[int, str], None] | None = None,
        models: list[str] | None = None,
    ) -> list[NormalizedListing]:
        """Scrapea hasta `max_pages` de cada modelo (o de la búsqueda general).

        `models` son rutas del portal ("bmw/serie_3"). `on_page(page, html)` recibe el
        HTML de cada página, numeradas seguidas. Un bloqueo detiene la ejecución:
        insistir solo lo alarga; lo ya leído se conserva.
        """
        listings: list[NormalizedListing] = []
        pages = range(1, min(max_pages, MAX_PAGE) + 1)
        fetched = 0
        for model in models or [None]:
            for page in pages:
                if fetched:
                    time.sleep(self._delay)
                try:
                    html = self._fetch(self._build_url(page, model))
                    fetched += 1
                    if on_page is not None:
                        on_page(fetched, html)
                    records = self.parser.parse(html)
                except (RuntimeError, ParseError) as exc:
                    if not listings:
                        raise RuntimeError(f"coches.net, {model or 'general'} página {page}: {exc}") from exc
                    logger.warning("coches.net se detiene en %s página %s: %s", model, page, exc)
                    return listings
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code != 404:
                        raise
                    logger.warning("coches.net no tiene la página de %s", model)
                    break
                for record in records:
                    try:
                        listings.append(self.mapper.map(record))
                    except (TypeError, ValueError) as exc:
                        logger.warning(
                            "Anuncio %s de coches_net descartado: %s", record.get("id"), exc
                        )
                if len(records) < _PAGE_SIZE:  # última página
                    break
        return listings
