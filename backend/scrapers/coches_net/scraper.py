"""Scraper de coches.net (ES): fetch del SRP → parser → mapper.

coches.net responde 200 a peticiones HTTP simples (verificado en vivo 2026-12), pero
a veces devuelve una página de bloqueo sin datos. El scraper la detecta y para.

Se busca por marca y, dentro, por familia (`/{marca}/{familia}/segunda-mano/`): las familias
salen de los enlaces de la página de la marca, no de una lista nuestra. Su `robots.txt`
permite esas rutas y su paginación hasta la 6; los filtros por parámetros (precio, año,
orden) y las páginas siguientes no, y no se usan.
"""

import logging
import re
import time
from collections import Counter
from collections.abc import Callable

import httpx

from scrapers.base.interfaces import BaseMapper, BaseParser, BaseScraper
from scrapers.base.models import NormalizedListing
from scrapers.base.slug import slug
from scrapers.coches_net.mapper import CochesNetMapper
from scrapers.coches_net.parser import CochesNetParser, ParseError

logger = logging.getLogger(__name__)

BASE_URL = "https://www.coches.net"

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
    def _build_url(page: int, target: str) -> str:
        url = f"{BASE_URL}/{target}/segunda-mano/"
        return url if page <= 1 else f"{url}?pg={page}"

    def _fetch(self, url: str) -> str:
        response = self._client.get(url)
        if response.status_code == 403:
            raise RuntimeError("coches.net bloqueó la petición (403).")
        response.raise_for_status()
        return response.text

    def run(
        self,
        brand: str,
        choose_family: Callable[[Counter], str | None],
        max_pages: int = 1,
        on_page: Callable[[int, str], None] | None = None,
    ) -> list[NormalizedListing]:
        """La página de una marca y hasta `max_pages - 1` de una de sus familias.

        `choose_family` recibe cuántos anuncios de cada (familia, modelo comercial) hay en la
        página de la marca, con la familia como en su dirección ("bmw/serie_3"), y devuelve la
        que se busca. `on_page(page, html)` recibe el HTML de cada página. Un bloqueo detiene
        la ejecución: insistir solo lo alarga; lo ya leído se conserva.
        """
        try:
            html, records = self._read(1, brand, on_page, 1)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 404:
                raise
            logger.warning("coches.net no tiene página de la marca %s", brand)
            return []
        listings = self._map(records)
        links = {
            slug(name): f"{brand}/{name}"
            for name in re.findall(rf"/{re.escape(brand)}/([a-z0-9_-]+)/segunda-mano", html)
        }
        families: Counter = Counter()
        for record in records:
            family = links.get(slug(str(record.get("model") or "")))
            for listing in self._map([record]) if family else []:
                families[family, listing.model] += 1
        family = choose_family(families)

        for page in range(1, min(max_pages - 1, MAX_PAGE) + 1) if family else ():
            time.sleep(self._delay)
            try:
                _, records = self._read(page, family, on_page, page + 1)
            except (RuntimeError, httpx.HTTPStatusError) as exc:
                logger.warning("coches.net se detiene en %s página %s: %s", family, page, exc)
                break
            listings += self._map(records)
            if len(records) < _PAGE_SIZE:  # última página
                break
        return listings

    def _read(
        self, page: int, target: str, on_page: Callable[[int, str], None] | None, number: int
    ) -> tuple[str, list[dict]]:
        try:
            html = self._fetch(self._build_url(page, target))
            if on_page is not None:
                on_page(number, html)
            return html, self.parser.parse(html)
        except (RuntimeError, ParseError) as exc:
            raise RuntimeError(f"coches.net, {target} página {page}: {exc}") from exc

    def _map(self, records: list[dict]) -> list[NormalizedListing]:
        listings = []
        for record in records:
            try:
                listings.append(self.mapper.map(record))
            except (TypeError, ValueError) as exc:
                logger.warning("Anuncio %s de coches_net descartado: %s", record.get("id"), exc)
        return listings
