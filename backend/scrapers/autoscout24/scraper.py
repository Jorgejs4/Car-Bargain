"""Scraper de AutoScout24: fetch del SRP → parser → mapper.

AutoScout24 responde 200 a peticiones HTTP simples (verificado en vivo 2026-08),
pero usa Akamai Bot Manager y puede bloquear ante ráfagas. La URL base acepta
el parámetro `cy` para filtrar por país europeo (E=ES, D=DE, F=FR, I=IT, etc.).
Se propaga el error de fetch (403) sin silenciarlo.

Para no saturar el portal se espera entre peticiones y se itera página a página.

Con `models` se busca cada modelo en cada país. Es lo que permite valorar: un
modelo local necesita varios anuncios del mismo coche en el mismo país.
"""

import logging
import time
import urllib.parse
from collections.abc import Callable

import httpx

from scrapers.autoscout24.mapper import AutoScout24Mapper
from scrapers.autoscout24.parser import AutoScout24Parser
from scrapers.base.interfaces import BaseMapper, BaseParser, BaseScraper
from scrapers.base.models import NormalizedListing

logger = logging.getLogger(__name__)

SEARCH_URL = "https://www.autoscout24.es/lst"

# Países de la UE que scrapeamos (cy= parámetro, dominio Accept-Language).
EU_COUNTRIES: list[tuple[str, str]] = [
    # AutoScout24 usa códigos de mercado propios en `cy`, no ISO-3166.
    # Por ejemplo, España es `E` (no `ES`) y Alemania `D` (no `DE`).
    ("E", "es-ES"),
    ("D", "de-DE"),
    ("F", "fr-FR"),
    ("I", "it-IT"),
    ("NL", "nl-NL"),
    ("B", "nl-BE"),
    ("A", "de-AT"),
    ("L", "fr-LU"),
]

_COUNTRY_DELAY_SECONDS = 5.0
_PAGE_SIZE = 20
_YEAR_PAGES = 2

_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


class AutoScout24BlockedError(RuntimeError):
    """El portal rechaza las peticiones (403)."""


class AutoScout24Scraper(BaseScraper):
    """Orquesta la recolección de anuncios de AutoScout24.

    Admite varios países y modelos, con 5 s de espera entre búsquedas.
    """

    source = "autoscout24"

    def __init__(
        self,
        parser: BaseParser | None = None,
        mapper: BaseMapper | None = None,
        *,
        client: httpx.Client | None = None,
        proxy: str | None = None,
        timeout: float = 30.0,
        country_delay: float = _COUNTRY_DELAY_SECONDS,
    ) -> None:
        super().__init__(parser or AutoScout24Parser(), mapper or AutoScout24Mapper())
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
        self._country_delay = country_delay

    @staticmethod
    def _build_url(
        page: int, country: str = "E", model: str | None = None, year: int | None = None
    ) -> str:
        params = {
            "atype": "C",
            "cy": country,
            "page": str(page),
        }
        if model is None:
            return f"{SEARCH_URL}?{urllib.parse.urlencode(params)}"
        # Lo más nuevo primero, y sin los coches que el portal ya marca dañados.
        params |= {"sort": "age", "desc": "1", "damaged_listing": "exclude"}
        if year is not None:
            params |= {"fregfrom": str(year), "fregto": str(year)}
        return f"{SEARCH_URL}/{urllib.parse.quote(model)}?{urllib.parse.urlencode(params)}"

    def _fetch(self, url: str) -> str:
        response = self._client.get(url)
        if response.status_code == 403:
            raise AutoScout24BlockedError(
                "autoscout24 bloqueó la petición (403). Revisa IP/proxy/user-agent "
                "o espera a que se levante el rate-limit."
            )
        response.raise_for_status()
        return response.text

    def run(
        self,
        max_pages: int = 1,
        on_page: Callable[[int, str], None] | None = None,
        country_codes: list[str] | None = None,
        models: list[str] | None = None,
        years: dict[str, list[int]] | None = None,
    ) -> list[NormalizedListing]:
        """Scrapea `max_pages` por cada país indicado.

        - `country_codes`: lista de códigos ISO (default: ["E"] para España).
          Pasar `None` para todos los países de la UE.
        - `models`: modelos a buscar ("volkswagen/golf"); sin ellos, los anuncios
          generales de cada país.
        - `years`: por modelo, años de matriculación que además se buscan aparte (unos
          40 anuncios de cada uno).
        - `on_page(page, html)`: se invoca con el raw de cada página.
        - Entre páginas y entre búsquedas se espera `country_delay` segundos. Un 403 detiene la
          ejecución: insistir tras un bloqueo solo lo alarga.
        """
        if country_codes is None:
            country_codes = ["E"]
        elif country_codes == ["EU"]:
            country_codes = [c for c, _ in EU_COUNTRIES]

        listings: list[NormalizedListing] = []
        searches = [
            (model, cy, year)
            for model in models or [None]
            for cy in country_codes
            for year in (None, *(years or {}).get(model, []))
        ]
        single_search = len(searches) == 1
        for i, (model, cy, year) in enumerate(searches):
            if i > 0:
                time.sleep(self._country_delay)

            try:
                for page in range(1, (_YEAR_PAGES if year else max_pages) + 1):
                    if page > 1:
                        time.sleep(self._country_delay)
                    html = self._fetch(self._build_url(page, cy, model, year))
                    if on_page is not None:
                        on_page(page, html)
                    records = self.parser.parse(html)
                    if not records:
                        break  # ya no quedan anuncios
                    mapped = 0
                    for record in records:
                        try:
                            listings.append(self.mapper.map(record))
                            mapped += 1
                        except (TypeError, ValueError) as exc:
                            logger.warning(
                                "Anuncio %s de autoscout24 descartado: %s",
                                record.get("id"),
                                exc,
                            )
                    logger.info(
                        "autoscout24 %s cy=%s año=%s p=%d → %d anuncios (mapeados: %d)",
                        model or "general",
                        cy,
                        year or "todos",
                        page,
                        len(records),
                        mapped,
                    )
                    if year and len(records) < _PAGE_SIZE:
                        break  # era la última
            except AutoScout24BlockedError:
                if not listings:
                    raise
                logger.warning("autoscout24 bloqueó la ejecución; se conserva lo ya leído")
                break
            except Exception:
                if single_search:
                    raise
                logger.exception("autoscout24 %s cy=%s falló; se continúa", model or "general", cy)

        return listings
