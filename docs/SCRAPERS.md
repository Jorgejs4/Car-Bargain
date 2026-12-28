# Scrapers: diagnóstico y guía de implementación

Este documento registra el estado real de cada fuente (verificado en vivo;
coches.net y AutoScout24, en diciembre de 2026) y explica **cómo construir un scraper funcional** de cada página.
Todo scraper entrega el mismo contrato: `NormalizedListing`
(`backend/scrapers/base/models.py`) mediante las interfaces
`BaseParser`/`BaseMapper`/`BaseScraper` (`backend/scrapers/base/interfaces.py`).

Contenido de este documento:

1. [Estado verificado por fuente](#1-estado-verificado-por-fuente)
2. [Patrón común de un scraper](#2-patrón-común-de-un-scraper)
3. [mobile.de](#3-mobilede)
4. [AutoScout24](#4-autoscout24)
5. [coches.net](#5-cochesnet)
6. [Anti-bot y resiliencia](#6-anti-bot-y-resiliencia)
7. [Cómo integrar una fuente nueva](#7-cómo-integrar-una-fuente-nueva)

---

## 1. Estado verificado por fuente

| Fuente | Live | Método de datos | Anti-bot | Estado |
|---|---|---|---|---|
| mobile.de | **403 bloqueado** | `window.__INITIAL_STATE__` (JSON SSR) | Akamai Bot Manager (TLS fingerprinting + challenge JS) | Funciona vía **Wayback** (`wayback.py`); sin tarea programada desde diciembre de 2026: siempre daba 403 |
| AutoScout24.es | **200 OK** | `__NEXT_DATA__` (JSON SSR) | Akamai, pero responde a GET con headers de navegador | **Funcional en vivo** (`scrapers/autoscout24/`) |
| coches.net | **200 OK** (bloquea tras unas 5 páginas seguidas) | `window.__staticRouterHydrationData` (JSON SSR escapado en string JS) | Página-challenge JS intercalada ("Ups! Parece que algo no va bien...") | **Funcional en vivo** (`scrapers/coches_net/`); para al primer bloqueo. 4 páginas a 20 s, sin bloqueo desde una IP doméstica ni desde el servidor |

> **Regla de oro:** nunca se silencian fallos de fetch; un bloqueo (403,
> página-challenge) se propaga como error. Solo se descartan anuncios
> individuales que no mapean bien.

---

## 2. Patrón común de un scraper

Cada fuente vive en `backend/scrapers/<fuente>/` con tres archivos:

```
scrapers/<fuente>/
├── parser.py   # BaseParser: HTML/JSON -> list[dict] (registros raw)
├── mapper.py   # BaseMapper: record dict -> NormalizedListing
├── scraper.py  # BaseScraper: fetch -> parse -> map -> validate
└── __init__.py # re-exporta las clases públicas
```

- **Parser** solo extrae; no traduce. Devuelve dicts crudos.
- **Mapper** traduce al vocabulario canónico del proyecto:
  - `fuel`: `petrol | diesel | electric | hybrid | plug-in-hybrid | lpg | cng | hydrogen`
  - `transmission`: `manual | automatic | semi-automatic | dual-clutch | cvt`
  - `seller_type`: `commercial | dealer | private`
  - Valores desconocidos/ausentes → `None` (nunca inventar señales).
- **Scraper** orquesta páginas y propaga errores de transporte (403/429/5xx).
- Identidad: `source_listing_id` único por fuente.

---

## 3. mobile.de

### Cómo funciona la página

mobile.de es una SPA. La página de búsqueda incrusta el estado SSR en:

```js
window.__INITIAL_STATE__ = {...}
```

Estructura del JSON (verificado contra snapshot Wayback 2025-12):

```
state["search"]["srp"]["data"]["searchResults"]["items"]   # lista de anuncios
state["search"]["srp"]["data"]["searchResults"]["page|numPages|hasNextPage"]
```

Cada anuncio raw tiene `id`, `make`, `model`, `price.grossAmount`,
`relativeUrl`, `contactInfo.typeLocalized`, `attr` (con `cn`, `loc`, `fr`,
`pw`, `ft`, `ml`, `cc`, `tr`, `emiss`) y `previewThumbnails`/`previewImage`.

### Cómo scrapearlo

- URL de búsqueda: `https://suchen.mobile.de/fahrzeuge/search.html`
  con `isSearchRequest=true&scopeId=C&page=N`.
- El host responde **403 a IPs de datacenter** (verificado). Para un live
  funcional:
  1. Configurar `scraper_proxy` en el `.env` con una IP residencial/alojada en
     el país, y `Accept-Language: de-DE`.
  2. O ejecutar con Playwright y leer `window.__INITIAL_STATE__` del DOM.
  3. Fallback offline: `scrapers/mobile_de/wayback.py` (CDX API → snapshot →
     mismo parser/mapper). Ver `scripts/scrape_mobile_de_wayback.py`.
- El `_fetch` reintenta 429/errores de red y propaga el 403.

### Fixtures y tests

- Fixture real: `backend/tests/fixtures/mobile_de/search_page.html` (24 anuncios).
- `backend/tests/scrapers/test_mobile_de.py` y `test_wayback.py`.

---

## 4. AutoScout24

### Cómo funciona la página

AutoScout24 es Next.js. Cada página (SRP y detalle) incrusta todo el estado en:

```html
<script id="__NEXT_DATA__" type="application/json"> {json} </script>
```

Estructura del SRP (verificado en vivo 2026-08):

```
data["props"]["pageProps"]["listings"]         # 20 anuncios por página
data["props"]["pageProps"]["numberOfResults"]  # total
data["props"]["pageProps"]["numberOfPages"]    # páginas (cap @200)
```

Cada anuncio raw:

```json
{
  "id": "17c65c53-...",
  "url": "/anuncios/...-17c65c53-...",
  "images": ["https://prod.pictures.autoscout24.net/..."],
  "price": {"priceRaw": 3890, "priceFormatted": "€ 3.890"},
  "vehicle": {"make": "Citroen", "model": "C4 Cactus", "modelVersionInput": "BlueHDi 100 Feel",
              "transmission": "manual", "fuel": "Diésel", "mileageInKm": "220.957 km"},
  "location": {"countryCode": "ES", "zip": "28914", "city": "Leganés"},
  "seller": {"type": "Dealer", "companyName": "..."},
  "vehicleDetails": [
    {"data": "10/2015", "ariaLabel": "Año"},
    {"data": "73 kW (99 CV)", "iconName": "speedometer", "ariaLabel": "Potencia"},
    ...
  ]
}
```

Nota: el SRP **no expone** año ni potencia de forma directa; se extraen de
`vehicleDetails` por `ariaLabel` ("Año", "Potencia"). CO₂ no está en el SRP.

### Cómo scrapearlo

- `robots.txt` prohíbe `/lst?…` (la búsqueda sin marca): no se usa. Siempre `/lst/{marca}` o
  `/lst/{marca}/{modelo}`. `cy=E` es España y `cy=D`, Alemania; `cy=D,F,I` los suma.
  Los códigos de AutoScout24 no son ISO: `F` = Francia, `I` = Italia,
  `NL` = Países Bajos, `B` = Bélgica, `A` = Austria y `L` = Luxemburgo.
- Por modelo y país: `https://www.autoscout24.es/lst/volkswagen/golf?atype=C&cy=D&page=1&sort=age&desc=1&damaged_listing=exclude`.
  Es el modo que usa la tarea: 5 modelos por turno en los 8 países y 2 páginas de cada uno,
  primero los que llevan más tiempo sin buscarse. La vuelta entera son dos días, dentro de los
  7 en que caduca un anuncio no visto.
- **Qué modelos se buscan** lo decide el programa; no hay ninguna lista
  (`workers/market_census.py`, tarea `scrape.market_census`, al final de cada turno):
  1. *Descubrir*: la página de una marca trae las 303 marcas del portal y los modelos de esa
     marca, del más anunciado al que menos. Una marca o un modelo nuevos entran solos.
  2. *Contar*: `numberOfResults` de cada modelo en España y en los otros siete países. En cada
     marca se para tras tres modelos seguidos con menos de `SCRAPER_MIN_SPAIN_ADS` (400) en
     España. 120 consultas por turno; cada dato vale 30 días y se guarda en Redis.
  3. *Elegir* `SCRAPER_FOLLOWED_MODELS` (40, lo que cabe en el plan gratuito): entre los que
     llegan a 400 en España, los de más oferta fuera por su porcentaje de oportunidades. Uno
     sin datos parte de la media, y uno ya seguido solo sale por otro un 25 % mejor.
  Hasta que el censo llega para todos, o si Redis falla, se completa con los modelos que más
  coches tienen ya en la base.
- En España se busca además a fondo (`scrape.autoscout24_spain`): 5 modelos por turno,
  primero los que llevan más tiempo sin buscarse y tienen menos coches, y
  40 páginas de cada uno, con 5 s entre páginas y un solo anuncio por coche. Los años con
  menos de 30 coches se buscan aparte con `fregfrom` y `fregto` (hasta 12 años, 2 páginas).
  Para adelantar un turno: workflow «Más coches de España» en la pestaña Actions.
- Ficha técnica (`NormalizedListing.specs`): códigos de generación, carrocería, motor y
  acabado, de `tracking.modelTaxonomy` en la búsqueda y de `listingDetails.vehicle` en la ficha.
  Sirven para comparar coches, no para enseñarlos. `generation` (`modelGroup`) es solo el modelo.
- Los coches a estrenar (`offerType: "N"`) no traen año: se toma el actual, con 0 km.
- Límites del plan gratuito de Neon (1 GB, 5 GB de tráfico y 100 horas al mes): la ingesta no
  descarga las direcciones de las fotos ya guardadas ni los datos que no compara (unos 0,9 KB
  menos de los 3,3 KB por anuncio). Cada coche ocupa la mitad desde que no se repiten datos ni
  fotos entre snapshots y solo se guardan las fotos con avisos: 7,6 KB frente a 16,6, medido el
  28 de diciembre de 2026 con 60 anuncios reales guardados de las dos maneras. Las fotos se analizan de 600 en 600
  anuncios por turno (`CV_LISTINGS_PER_RUN`) para que la base pueda dormirse.
- `__NEXT_DATA__` se lee con un solo `httpx.get` con headers de navegador
  (verificado: 200, 20 anuncios). No hace falta Scrapfly.
- Paginación: `&page=N`. `numberOfPages` viene en el primer SRP.
- Mapper: traduce `fuel`/`transmission`/`seller.type` al vocabulario canónico
  y convierte `mileageInKm` español ("220.957 km" → 220957) y potencia a kW.

### Fixtures y tests

- Fixture real: `backend/tests/fixtures/autoscout24/srp.json` (2 anuncios).
- `backend/tests/scrapers/test_autoscout24.py`.

---

## 5. coches.net

### Cómo funciona la página

El estado va incrustado como **string JS escapado** (formato de diciembre de 2026; el
anterior era `window.__INITIAL_PROPS__`):

```html
<script>window.__staticRouterHydrationData = JSON.parse("...")</script>
```

`parser.py` lo decodifica y localiza la lista de anuncios. Los listados dan unos 35 anuncios
por página, sin CO₂, transmisión ni descripción: eso se busca en la ficha.

### Cómo scrapearlo

- Por marca y familia: `https://www.coches.net/{marca}/segunda-mano/` y
  `https://www.coches.net/{marca}/{familia}/segunda-mano/?pg=N`. No hay lista: en cada turno
  toca una marca de los modelos seguidos (los elige el censo de AutoScout24), su página enlaza
  las familias y se busca la que tenga modelos seguidos y lleve más tiempo sin buscarse. Solo
  se guardan los coches de modelos seguidos.
- `robots.txt` prohíbe pasar de la página 6: es el tope del código.
- Bloquea tras unas 5 páginas a 5 s (responde 200 con una página de disculpa). No se
  esquiva: 20 s entre páginas, 4 páginas por turno (la marca y tres de la familia), 40 fichas por turno a
  una por minuto (sin bloqueos en el servidor el 27-12-2026), y al
  primer bloqueo se para y se guarda lo leído. Las fichas esperan entonces 5 horas.
- El portal agrupa versiones en familias («Serie 3», «Clase C»). `commercial_model()` saca el
  modelo comercial del título («320», «C 220») para compararlo con AutoScout24. Si el título
  no lo dice, se queda la familia.
- `creationDate` da la fecha de publicación.

### Fixtures y tests

- Fixtures reales: `backend/tests/fixtures/coches_net/srp.json` (2 anuncios) y
  `blocked.html` (página-challenge).
- `backend/tests/scrapers/test_coches_net.py`.

---

## 6. Anti-bot y resiliencia

- **Headers realistas siempre** (User-Agent + Accept-Language del país).
- **403/429**: reintentos con backoff (`_fetch` de cada scraper); 403 de botas
  de seguridad se propaga como `RuntimeError` con diagnóstico.
- **Detección de bloqueo por contenido**: cuando el anti-bot devuelve 200 con
  una página-challenge, el parser no encuentra su marcador → el scraper eleva
  error (caso coches.net).
- **Proxy configurable**: `scraper_proxy` en `app/core/config.py` (lee `.env`).
- **Histórico sin red**: mobile.de tiene `wayback.py` como vía offline.
- **Respetar rate limits**: cuatro turnos al día y una espera entre páginas propia de cada
  portal evitan ráfagas.

---

## 7. Cómo integrar una fuente nueva

1. Crear `backend/scrapers/<fuente>/` con `parser.py`, `mapper.py`, `scraper.py` 
   (`BaseScraper` requiere `source` y `run(max_pages, on_page)`).
2. Inspeccionar la fuente en vivo (JSON SSR: `__NEXT_DATA__`,
   `__INITIAL_STATE__`, etc.) y guardar un fixture real con 2+ anuncios.
3. Tests: `backend/tests/scrapers/test_<fuente>.py` (parser, mapper, scraper
   con `MockTransport`, casos de rechazo y 403).
4. Añadir la task Celery en `workers/tasks.py` (`scrape.<fuente>` usando
   `_run_scrape`) + beat en `workers/celery_app.py`.
5. Añadir el endpoint `POST /internal/scrapers/<fuente>` en
   `app/api/routes/internal.py` + tests.
6. Verificar end-to-end con `ingest_listings` sobre la DB de dev.

El pipeline compartido (ingesta, `condition_signals`, vehicle matching,
descarga de imágenes, CV) reutiliza el `NormalizedListing` sin cambios.
