"""Tasks Celery del pipeline de scraping y análisis (Fases 2-3).

- `scrape.*`: scraper -> raw HTML -> ingesta. No encolan nada por anuncio: cada mensaje gasta
  comandos de Upstash, y las tareas `*_pending` ya recogen lo nuevo y lo que ha cambiado.
- `analyze_listing_images`: daño visual por foto (CLIP zero-shot) -> `photo_analyses` +
  agregación en `listing.photo_signals` + `needs_review`/`risk_score`.
- `analyze_pending_listings`: encola los anuncios sin la nota de fotos actual, histórico incluido.
- `update_listing_status`: marca STALE lo que lleva días sin verse.
- Lock Redis anti-solapamiento y observabilidad mínima por ejecución.
"""

import logging
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import redis
from app.core.config import settings
from app.db.session import SessionLocal
from app.engines.valuation import score_all
from app.models import (
    AlertPreference,
    Listing,
    ListingEvent,
    ListingEventType,
    ListingSnapshot,
    ListingStatus,
    Notification,
    NotificationStatus,
    PhotoAnalysis,
    PushSubscription,
    User,
    Vehicle,
)
from app.schemas.photo_analysis import PhotoAnalysisResult
from app.services import push
from app.services.alerts import EvalResult, evaluate_alerts
from app.services.cash_price import cash_price, listed_price, newly_found_surcharge
from app.services.detail_text import DetailBlockedError, fetch_listing_detail
from app.services.email_sender import alert_mailbox, send_deal_email
from app.services.ingest import ingest_listings, latest_photos, stored_data
from app.services.listing_images import delete_local_images, ensure_local_images
from app.services.normalization import normalize_identity
from app.services.photo_analysis import (
    aggregate_photo_signals,
    evaluate_damage_risk,
    is_warning,
    without_photos,
)
from app.services.photo_value import PHOTO_VALUE_VERSION, photo_value
from app.services.raw_store import save_raw
from app.services.reanalysis import reanalyze_stored_text
from app.services.status import mark_unseen_as_stale
from app.services.storage import free_space
from app.services.vision import (
    MODEL_VERSION,
    VisionUnavailableError,
    analyze_image_file,
    get_vision_analyzer,
    release_vision_analyzer,
)
from app.services.worker_activity import note_activity, publish_last_run
from celery.signals import task_postrun, task_prerun
from scrapers.autoscout24.scraper import AutoScout24Scraper
from scrapers.base.condition import (
    ANALYZER_VERSION,
    extract_condition_signals,
    languages_for_country,
)
from scrapers.base.detail import html_to_text, seller_text
from scrapers.base.interfaces import BaseScraper
from scrapers.base.models import NormalizedListing
from scrapers.base.slug import slug
from scrapers.coches_net.scraper import CochesNetScraper
from scrapers.mobile_de.scraper import MobileDeScraper
from sqlalchemy import and_, case, delete, func, or_, select, update
from sqlalchemy.orm import Session

from workers import market_census
from workers.celery_app import celery_app
from workers.memory import return_free_memory

logger = logging.getLogger(__name__)

_LOCK_KEY_TEMPLATE = "scraper:{}:running"


def _redis() -> redis.Redis:
    return redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)


def _acquire_lock(source: str) -> bool:
    """Adquiere el lock anti-solapamiento por fuente. Fail-open si Redis no está disponible."""
    try:
        acquired = _redis().set(
            _LOCK_KEY_TEMPLATE.format(source), "1", nx=True, ex=settings.scraper_lock_ttl_seconds
        )
        return bool(acquired)
    except redis.RedisError:
        logger.warning("Redis no disponible; se continúa sin lock")
        return True


def _release_lock(source: str) -> None:
    """Libera el lock al terminar; el TTL protege frente a procesos caídos."""
    try:
        _redis().delete(_LOCK_KEY_TEMPLATE.format(source))
    except redis.RedisError:
        logger.warning("No se pudo liberar el lock de %s", source)


def _latest_snapshot(session: Session, listing_id: int) -> ListingSnapshot | None:
    return session.scalar(
        select(ListingSnapshot)
        .where(ListingSnapshot.listing_id == listing_id)
        .order_by(ListingSnapshot.scraped_at.desc())
        .limit(1)
    )


def _photo_urls(session: Session, listing_id: int) -> tuple[str, str, list[str]] | None:
    """Portal, identificador y fotos del anuncio, sin bajar lo demás."""
    row = session.execute(
        select(Listing.source, Listing.source_listing_id, latest_photos(Listing.id)).where(
            Listing.id == listing_id
        )
    ).one_or_none()
    return (row[0], row[1], list(row[2] or [])) if row else None


def _risk(photo_signals: dict | None, text_signals: dict | None) -> tuple[Decimal, bool]:
    risk, needs_review = evaluate_damage_risk(photo_signals, text_signals)
    return Decimal(str(risk)), needs_review


@task_prerun.connect
def _free_photo_model(task=None, **_) -> None:
    """El modelo de fotos y un scraper juntos van muy justos en los 512 MB del worker."""
    if task is not None and not task.name.startswith("images."):
        release_vision_analyzer()
        return_free_memory()


@task_postrun.connect
def _finish_task(task=None, **_) -> None:
    """Sin devolver la memoria, cada tarea deja su pico y la siguiente se suma encima."""
    return_free_memory()
    if task is not None:
        note_activity(task.name)


@celery_app.task(
    name="scrape.mobile_de",
    autoretry_for=(httpx.HTTPError,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def scrape_mobile_de(
    max_pages: int = 1,
    save_raw_response: bool = True,
) -> dict:
    """Scrapea mobile.de e ingesta los anuncios. Devuelve un resumen serializable."""
    return _run_scrape(
        "mobile_de",
        MobileDeScraper(),
        max_pages=max_pages,
        save_raw_response=save_raw_response,
    )


def followed_models(db: Session) -> list[str]:
    """Los modelos a los que se dedican las búsquedas, elegidos con el censo y los resultados.

    Mientras el censo no llega para todos se completa con los que más coches tienen ya.
    """
    size = settings.scraper_followed_models
    results = results_by_model(db)
    try:
        client = _redis()
        census = market_census.load(client)
        week_ago = time.time() - 7 * 86_400
        following = [m for m, at in _searched_at(_SPAIN_SEARCHES_KEY).items() if at > week_ago]
    except redis.RedisError:
        logger.warning("Redis no disponible: se siguen los modelos con más coches")
        census, following = {}, []
    models = market_census.choose(
        census,
        results,
        _target_key,
        size=size,
        min_spain=settings.scraper_min_spain_ads,
        following=following,
    )
    known = {_target_key(m) for m in census if "/" in m}
    stocked = sorted(results.items(), key=lambda item: (-item[1][1], item[0]))
    rest = [f"{slug(brand)}/{slug(model)}" for (brand, model), _ in stocked if (brand, model) not in known]
    return models + rest[: size - len(models)]


def results_by_model(db: Session) -> dict[tuple, tuple[int, int]]:
    """Oportunidades y coches a la venta de cada modelo."""
    good = Listing.net_margin >= settings.min_net_margin
    totals: dict[tuple, tuple[int, int]] = {}
    for brand, model, found, cars in db.execute(
        select(Vehicle.brand, Vehicle.model, func.count().filter(good), func.count())
        .join(Listing, Listing.vehicle_id == Vehicle.id)
        .where(
            Listing.status == ListingStatus.ACTIVE,
            Listing.is_historical.is_(False),
            Listing.duplicate_of_id.is_(None),
            Vehicle.brand.is_not(None),
            Vehicle.model.is_not(None),
        )
        .group_by(Vehicle.brand, Vehicle.model)
    ):
        key = _model_key(brand, model)
        before = totals.get(key, (0, 0))
        totals[key] = (before[0] + found, before[1] + cars)
    return totals


@celery_app.task(
    name="scrape.autoscout24",
    autoretry_for=(httpx.HTTPError,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def scrape_autoscout24(
    max_pages: int = 1,
    save_raw_response: bool = True,
) -> dict:
    """Busca en toda la UE los modelos que tocan en este turno e ingesta los anuncios."""
    with SessionLocal() as db:
        followed = followed_models(db)
    models = longest_unsearched(followed, _EUROPE_SEARCHES_KEY)[: settings.scraper_models_per_run]
    summary = _run_scrape(
        "autoscout24",
        AutoScout24Scraper(),
        max_pages=max_pages,
        save_raw_response=save_raw_response,
        scraper_kwargs={"country_codes": ["EU"], "models": models},
    )
    if not summary.get("skipped"):
        _note_search(_EUROPE_SEARCHES_KEY, models)
    return summary


@celery_app.task(name="scrape.market_census")
def scrape_market_census() -> dict:
    """Descubre qué modelos hay en el mercado y cuántos de cada uno."""
    if not _acquire_lock("autoscout24"):
        return {"skipped": True, "reason": "lock"}
    try:
        used = market_census.advance(
            _redis(),
            AutoScout24Scraper(),
            requests=settings.scraper_census_requests,
            min_spain=settings.scraper_min_spain_ads,
        )
    finally:
        _release_lock("autoscout24")
    logger.info("scrape.market_census: %s consultas", used)
    return {"requests": used}


@celery_app.task(
    name="scrape.autoscout24_spain",
    autoretry_for=(httpx.HTTPError,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 1},
)
def scrape_autoscout24_spain() -> dict:
    """Busca a fondo en España: sin muchos comparables no se sabe por cuánto vender.

    Lo más nuevo de cada modelo y, aparte, los años con pocos coches.
    """
    with SessionLocal() as db:
        cars = cars_by_year(db)
        followed = followed_models(db)

    def spanish(model: str) -> int:
        return sum(spain for spain, _ in cars.get(_target_key(model), {}).values())

    turn = longest_unsearched(followed, _SPAIN_SEARCHES_KEY, first=spanish)
    models = turn[: settings.scraper_spain_models_per_run]
    years = sparse_years(cars, models)
    summary = _run_scrape(
        "autoscout24",
        AutoScout24Scraper(),
        max_pages=settings.scraper_spain_pages,
        save_raw_response=False,
        unique_cars=True,
        scraper_kwargs={"country_codes": ["E"], "models": models, "years": years},
    )
    if not summary.get("skipped"):
        _note_search(_SPAIN_SEARCHES_KEY, models)
    return summary


_SPAIN_SEARCHES_KEY = "scraper:spain:searched_at"
_EUROPE_SEARCHES_KEY = "scraper:europe:searched_at"
_COCHES_NET_SEARCHES_KEY = "scraper:coches_net:searched_at"  # marcas y familias


def _searched_at(key: str) -> dict[str, float]:
    return {name.decode(): float(at) for name, at in _redis().hgetall(key).items()}


def longest_unsearched(
    names: list[str], key: str, *, first: Callable[[str], float] = lambda _: 0
) -> list[str]:
    """Los que llevan más tiempo sin buscarse; a igualdad, los de menor `first`.

    Con turnos fijos, uno fallido dejaba a sus modelos dos días más sin coches, y repetir
    la tarea a mano buscaba los mismos.
    """
    try:
        searched = _searched_at(key)
    except redis.RedisError:
        logger.warning("Redis no disponible: los turnos rotan por horas")
        turn = int(time.time() // (6 * 3600)) * settings.scraper_models_per_run % max(len(names), 1)
        return names[turn:] + names[:turn]
    return sorted(names, key=lambda name: (searched.get(name, 0.0), first(name)))


def _note_search(key: str, names: list[str]) -> None:
    if not names:
        return
    try:
        _redis().hset(key, mapping=dict.fromkeys(names, time.time()))
    except redis.RedisError:
        logger.warning("No se pudo anotar la búsqueda en %s", key)


# (año) -> [coches en España, anuncios en otros países]
CarsByYear = dict[int, list[int]]


def cars_by_year(db: Session) -> dict[tuple, CarsByYear]:
    """Cuántos coches hay a la venta de cada modelo y año."""
    counts = db.execute(
        select(
            Vehicle.brand,
            Vehicle.model,
            Vehicle.year,
            func.count().filter(Listing.country == "ES", Listing.duplicate_of_id.is_(None)),
            func.count().filter(Listing.country != "ES"),
        )
        .join(Listing, Listing.vehicle_id == Vehicle.id)
        .where(
            Listing.status == ListingStatus.ACTIVE,
            Listing.is_historical.is_(False),
            Vehicle.year.is_not(None),
        )
        .group_by(Vehicle.brand, Vehicle.model, Vehicle.year)
    ).all()
    found: dict[tuple, dict[int, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for brand, model, year, spain, abroad in counts:
        total = found[_model_key(brand, model)][year]
        total[0] += spain
        total[1] += abroad
    return found


def sparse_years(cars: dict[tuple, CarsByYear], models: list[str]) -> dict[str, list[int]]:
    """Años de cada modelo con pocos coches en España, primero los más anunciados fuera.

    Son los que dejan sin precio de venta a los coches que se podrían importar.
    """
    result = {}
    for target in models:
        years = cars.get(_target_key(target), {})
        sparse = [y for y, (spain, _) in years.items() if spain < settings.scraper_spain_min_per_year]
        sparse.sort(key=lambda y: (-years[y][1], -y))
        result[target] = sparse[: settings.scraper_spain_max_years]
    return result


def _target_key(target: str) -> tuple:
    return _model_key(*target.split("/", 1))


def _model_key(brand: str, model: str) -> tuple:
    """La dirección del portal escribe "a-180" e "id-3"; el anuncio, "A 180" e "ID.3"."""
    brand, model = (slug(name).replace("-", " ") for name in (brand, model))
    identity = normalize_identity(brand=brand, model=model)
    return identity["brand"], identity["model"]


def _unique_cars(listings: list[NormalizedListing]) -> list[NormalizedListing]:
    """Un anuncio por coche: las cadenas repiten el mismo en cada ciudad."""
    cars: dict[tuple, NormalizedListing] = {}
    for listing in listings:
        key = (listing.brand, listing.model, listing.year, listing.mileage, listing.price)
        cars.setdefault(key if listing.mileage else (listing.source_listing_id,), listing)
    return list(cars.values())


@celery_app.task(
    name="scrape.coches_net",
    autoretry_for=(httpx.HTTPError,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def scrape_coches_net(
    max_pages: int = settings.coches_net_pages,
    save_raw_response: bool = True,
) -> dict:
    """Busca en coches.net la marca que toca y, dentro, una familia con modelos seguidos.

    Solo se guardan los coches de modelos seguidos: los demás no tendrían con qué compararse.
    """
    with SessionLocal() as db:
        followed = {_target_key(model) for model in followed_models(db)}
    brands = sorted({brand for brand, _ in followed})
    if not brands:
        return {"source": "coches_net", "skipped": True, "reason": "sin modelos"}
    brand = longest_unsearched(brands, _COCHES_NET_SEARCHES_KEY)[0]
    searched = [brand]

    def choose_family(ads: Counter) -> str | None:
        cars: Counter = Counter()
        for (family, model), n in ads.items():
            if _model_key(brand, model) in followed:
                cars[family] += n
        order = longest_unsearched(sorted(cars), _COCHES_NET_SEARCHES_KEY, first=lambda f: -cars[f])
        searched.extend(order[:1])
        return order[0] if order else None

    summary = _run_scrape(
        "coches_net",
        CochesNetScraper(),
        max_pages=max_pages,
        save_raw_response=save_raw_response,
        unique_cars=True,
        keep=lambda ad: _model_key(ad.brand, ad.model) in followed,
        scraper_kwargs={"brand": _coches_net_brand(brand), "choose_family": choose_family},
    )
    if not summary.get("skipped"):
        _note_search(_COCHES_NET_SEARCHES_KEY, searched)
    return summary


def _coches_net_brand(brand: str) -> str:
    """Escribe los espacios con guion bajo ("land_rover") y conserva los guiones."""
    return "_".join(slug(word) for word in brand.split())


def _run_scrape(
    source: str,
    scraper: BaseScraper,
    *,
    max_pages: int,
    save_raw_response: bool,
    unique_cars: bool = False,
    keep: Callable[[NormalizedListing], bool] | None = None,
    scraper_kwargs: dict | None = None,
) -> dict:
    """Ejecuta un scraper genérico: lock → fetch → ingesta → resumen."""
    started = time.monotonic()
    if not _acquire_lock(source):
        logger.info("%s: ya hay una ejecución en curso; se omite", source)
        return {"source": source, "skipped": True, "reason": "lock"}

    def _save_raw(page: int, html: str) -> None:
        if save_raw_response:
            save_raw(html, source, f"srp_page_{page}.html")

    try:
        listings = scraper.run(max_pages=max_pages, on_page=_save_raw, **(scraper_kwargs or {}))
        if keep is not None:
            listings = [listing for listing in listings if keep(listing)]
        if unique_cars:
            listings = _unique_cars(listings)

        db = SessionLocal()
        try:
            result = ingest_listings(db, listings)
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

        duration_ms = int((time.monotonic() - started) * 1000)
        summary = {
            "source": source,
            "listings": len(listings),
            "repeated": max(0, len(listings) - result.listings_created),
            "duration_ms": duration_ms,
            **asdict(result),
        }
        logger.info(
            "%s: %s anuncios (%s ms) | creados=%s actualizados=%s snapshots=%s "
            "eventos=%s omitidos=%s",
            source,
            len(listings),
            duration_ms,
            result.listings_created,
            result.listings_updated,
            result.snapshots_appended,
            result.events_emitted,
            result.skipped,
        )
        publish_last_run(summary, source)
        return summary
    except Exception as exc:
        publish_last_run({"source": source, "error": type(exc).__name__}, source)
        raise
    finally:
        _release_lock(source)


# Portales que han bloqueado una ficha: insistir solo alarga el bloqueo.
_blocked_until: dict[str, float] = {}
_BLOCK_PAUSE_SECONDS = 5 * 3600
_PENDING_EXPIRES = 5 * 3600 + 1800  # antes del turno siguiente, para no repetir
_DETAIL_BATCH = 50
_PHOTO_BATCH = 20  # unos 8 minutos: es lo que puede esperar una tarea más urgente


# Las tareas de un solo anuncio son miles al día y nadie lee su resultado: guardarlo
# gastaba comandos del plan gratuito de Upstash.
@celery_app.task(
    name="text.enrich",
    ignore_result=True,
    autoretry_for=(httpx.HTTPError,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 2},
)
def enrich_listing_text(listing_id: int) -> dict:
    """Obtiene descripción de detalle y analiza título + descripción."""
    return _read_detail(listing_id)


@celery_app.task(name="text.enrich_batch", ignore_result=True)
def enrich_listing_batch(listing_ids: list[int]) -> dict:
    """Lee varias fichas en una sola tarea: cada mensaje gasta comandos de Upstash."""
    failed = 0
    for listing_id in listing_ids:
        try:
            if _read_detail(listing_id)["status"] == "blocked":
                break  # las demás quedan pendientes para el turno siguiente
        except Exception:
            # Sigue pendiente; un anuncio raro no deja sin leer a los demás.
            failed += 1
            logger.warning("No se pudo leer la ficha de %s", listing_id, exc_info=True)
    return {"listings": len(listing_ids), "failed": failed}


def _mark_gone(db: Session, listing: Listing) -> None:
    """El portal dice que el anuncio ya no existe: se deja de ofrecer.

    Pasa a STALE y no a REMOVED, que se reserva para ausencias repetidas.
    """
    if listing.status != ListingStatus.ACTIVE:
        return
    listing.status = ListingStatus.STALE
    db.add(
        ListingEvent(
            listing_id=listing.id,
            event_type=ListingEventType.STATUS_CHANGED,
            event_timestamp=datetime.now(timezone.utc),
            old_value={"status": ListingStatus.ACTIVE.value},
            new_value={"status": ListingStatus.STALE.value},
        )
    )


def _read_detail(listing_id: int) -> dict:
    db = SessionLocal()
    try:
        listing = db.get(Listing, listing_id)
        if listing is None or not listing.url:
            return {"listing_id": listing_id, "status": "not_found"}
        latest = _latest_snapshot(db, listing_id)
        if latest is None:
            return {"listing_id": listing_id, "status": "no_snapshot"}
        if time.monotonic() < _blocked_until.get(listing.source, 0):
            return {"listing_id": listing_id, "status": "blocked"}

        fetch_status = "ok"
        try:
            detail = fetch_listing_detail(listing.source, listing.url)
        except DetailBlockedError:
            # Queda pendiente para el siguiente turno, igual que las demás de ese portal.
            _blocked_until[listing.source] = time.monotonic() + _BLOCK_PAUSE_SECONDS
            return {"listing_id": listing_id, "status": "blocked"}
        except httpx.HTTPStatusError as exc:
            # Una ficha que ya no existe no vuelve: se anota y no se repite.
            if exc.response.status_code not in (404, 410):
                raise
            detail = {}
            fetch_status = f"http_{exc.response.status_code}"
        if fetch_status != "ok" or detail.get("active") is False:
            _mark_gone(db, listing)
        listing.last_verified_at = datetime.now(timezone.utc)

        # Se guarda el texto original del vendedor: el análisis lee cada idioma
        # directamente y así no depende de un traductor externo con cuota.
        old_text = html_to_text(seller_text(latest.description))
        description = detail.get("description") or old_text
        seller_comment = detail.get("seller_comment") or seller_text(latest.seller_comment)
        if fetch_status == "ok" and not description:
            fetch_status = "not_found"
        signals = extract_condition_signals(
            "\n".join(part for part in (latest.title, description, seller_comment) if part),
            lang=languages_for_country(listing.country),
            source="listing_detail_lexicon",
            title=latest.title,
            description=description,
            declared=detail.get("declared"),
        )
        signals["detail_fetched"] = True
        signals["specs_read"] = True
        signals["offer_checked"] = True
        signals["detail_fetch_status"] = fetch_status
        listing.text_signals = signals
        listing.risk_score, listing.needs_review = _risk(listing.photo_signals, signals)

        co2 = detail.get("co2_g_km")
        if co2 is not None and listing.vehicle_id:
            vehicle = db.get(Vehicle, listing.vehicle_id)
            if vehicle is not None and vehicle.co2_g_km is None:
                vehicle.co2_g_km = co2

        if listing.published_at is None and detail.get("published_at"):
            listing.published_at = datetime.fromisoformat(detail["published_at"])
        if listing.seller_type is None:
            listing.seller_type = detail.get("seller_type")

        known = latest.raw_data or {}
        listed = listed_price(latest.price, known) if latest.price is not None else None
        # El precio de la ficha es el de ahora: puede haber cambiado desde la búsqueda.
        current = detail.get("price") or listed
        cash = cash_price(description, current) if current else None
        price = latest.price if current is None else Decimal(str(cash or current))
        financed = current if cash else None
        # Solo lo que suma conocer el contado; un cambio del vendedor no cuenta aquí.
        surcharge = newly_found_surcharge(known, price, financed) if listed else Decimal(0)
        if surcharge and listing.initial_price is not None:
            listing.initial_price += surcharge
        read = {
            name: detail[name]
            for name in ("co2_g_km", "weight_kg", "transmission", "equipment", "upholstery")
            if detail.get(name) is not None and detail[name] != known.get(name)
        }
        specs = {**(detail.get("specs") or {}), **(known.get("specs") or {})}
        if specs != (known.get("specs") or {}):
            read["specs"] = specs
        if (
            description != latest.description
            or seller_comment != latest.seller_comment
            or read
            or price != latest.price
            or financed != known.get("financed_price")
        ):
            now = datetime.now(timezone.utc)
            db.add(
                ListingSnapshot(
                    listing_id=listing.id,
                    scraped_at=now,
                    price=price,
                    currency=latest.currency,
                    mileage=latest.mileage,
                    title=latest.title,
                    description=description,
                    seller_comment=seller_comment,
                    seller_type=listing.seller_type,
                    location=latest.location,
                    raw_data=stored_data({**known, "financed_price": financed, **read}),
                )
            )
            # Leer la ficha por primera vez no es un cambio hecho por el vendedor.
            if latest.price is not None and latest.price + surcharge != price:
                db.add(
                    ListingEvent(
                        listing_id=listing.id,
                        event_type=ListingEventType.PRICE_CHANGED,
                        event_timestamp=now,
                        old_value={"price": str(latest.price + surcharge)},
                        new_value={"price": str(price)},
                    )
                )
            if old_text and description != old_text:
                db.add(
                    ListingEvent(
                        listing_id=listing.id,
                        event_type=ListingEventType.DESCRIPTION_CHANGED,
                        event_timestamp=now,
                        old_value={"description": latest.description},
                        new_value={"description": description},
                    )
                )
        db.commit()
        return {
            "listing_id": listing_id,
            "status": "done",
            "description": bool(description),
            "deal_eligible": signals["deal_eligible"],
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def pending_text_ids(db: Session, limit: int) -> tuple[list[int], list[int]]:
    """Anuncios vivos sin ficha leída por la versión actual: `(coches.net, el resto)`."""
    portion = min(settings.coches_net_details_per_run, limit)
    slow = _pending_text(db, Listing.source == "coches_net", portion)
    return slow, _pending_text(db, Listing.source != "coches_net", limit - len(slow))


def _pending_text(db: Session, source_filter, limit: int) -> list[int]:
    signals = Listing.text_signals
    unread = or_(
        signals.is_(None),
        func.coalesce(signals["detail_fetched"].astext, "") != "true",
        func.coalesce(signals["detail_outdated"].astext, "") == "true",
        func.coalesce(signals["analyzer_version"].astext, "") != ANALYZER_VERSION,
    )
    without_specs = and_(
        Listing.source == "autoscout24", func.coalesce(signals["specs_read"].astext, "") != "true"
    )
    # Una oportunidad se comprueba una vez y, si deja de salir en las búsquedas, cada
    # pocos días: puede haberse vendido o cambiado de precio.
    before = datetime.now(timezone.utc) - timedelta(hours=settings.recheck_after_hours)
    unchecked = and_(
        Listing.net_margin >= settings.min_net_margin,
        Listing.duplicate_of_id.is_(None),
        or_(
            func.coalesce(signals["offer_checked"].astext, "") != "true",
            and_(
                Listing.last_seen_at < before,
                func.coalesce(Listing.last_verified_at, Listing.last_seen_at) < before,
            ),
        ),
    )
    return list(
        db.scalars(
            select(Listing.id)
            .where(
                source_filter,
                Listing.status == ListingStatus.ACTIVE,
                Listing.is_historical.is_(False),
                or_(unread, without_specs, unchecked),
            )
            # Primero los que más margen prometen: son los que urge confirmar. Los que ya se
            # leyeron cuando aún no se guardaba la ficha técnica van después de los demás.
            .order_by(
                case((unread, 0), (unchecked, 1), else_=2),
                func.coalesce(
                    Listing.predicted_price_es - Listing.total_cost_es, Listing.absolute_margin
                )
                .desc()
                .nullslast(),
                Listing.last_seen_at.desc().nullslast(),
            )
            .limit(limit)
        )
    )


@celery_app.task(name="text.enrich_pending")
def enrich_pending_text(limit: int = settings.details_per_run) -> dict:
    """Encola las fichas sin leer: coches.net espaciadas y el resto en tandas."""
    db = SessionLocal()
    try:
        slow, rest = pending_text_ids(db, limit)
        for i, listing_id in enumerate(slow):
            enrich_listing_text.apply_async(
                (listing_id,),
                countdown=i * settings.coches_net_detail_seconds,
                expires=_PENDING_EXPIRES,
            )
        for i in range(0, len(rest), _DETAIL_BATCH):
            enrich_listing_batch.apply_async(
                (rest[i : i + _DETAIL_BATCH],), expires=_PENDING_EXPIRES
            )
        return {"queued": len(slow) + len(rest)}
    finally:
        db.close()


def _photo_sample(urls: list[str]) -> list[str]:
    """Reparte el cupo por toda la galería: las primeras fotos son solo exteriores."""
    limit = settings.cv_max_images
    if len(urls) <= limit:
        return urls
    return [urls[i * len(urls) // limit] for i in range(limit)]


def _mark_without_photos(listing_id: int) -> None:
    """Deja constancia para no volver a pedir fotos que ya no existen."""
    db = SessionLocal()
    try:
        listing = db.get(Listing, listing_id)
        if listing is not None:
            signals = without_photos(listing.photo_signals) | {"value_version": PHOTO_VALUE_VERSION}
            signals.pop("photos_outdated", None)
            listing.photo_signals = signals
            db.commit()
    finally:
        db.close()


# En Redis, 9 es la última prioridad: las fotos son lentas (hasta 16 por coche) y
# no deben retrasar los scrapers, la lectura de fichas ni el cálculo de precios.
@celery_app.task(name="images.analyze", priority=9, ignore_result=True)
def analyze_images_batch(listing_ids: list[int]) -> dict:
    """Analiza varios anuncios en una sola tarea: cada mensaje gasta comandos de Upstash."""
    failed = 0
    for listing_id in listing_ids:
        try:
            analyze_listing_images(listing_id)
        except Exception:
            # Sigue pendiente; un anuncio raro no deja sin mirar a los demás.
            failed += 1
            logger.warning("No se pudieron analizar las fotos de %s", listing_id, exc_info=True)
        return_free_memory()
    return {"listings": len(listing_ids), "failed": failed}


def analyze_listing_images(listing_id: int) -> dict:
    """Analiza las fotos del último snapshot (CLIP zero-shot) y actualiza el listing."""
    if not settings.cv_enabled:
        return {"listing_id": listing_id, "status": "cv_disabled", "analyzed": 0, "failed": 0}
    try:
        analyzer = get_vision_analyzer()
    except VisionUnavailableError as exc:
        logger.info("CV no disponible para listing %s: %s", listing_id, exc)
        return {"listing_id": listing_id, "status": "cv_unavailable", "analyzed": 0, "failed": 0}

    db = SessionLocal()
    try:
        found = _photo_urls(db, listing_id)
    finally:
        db.close()
    if found is None:
        return {"listing_id": listing_id, "status": "not_found", "analyzed": 0, "failed": 0}
    source, source_listing_id, urls = found

    sample = _photo_sample(urls)
    local = ensure_local_images(source, source_listing_id, sample)
    if local["gone"] == len(sample):  # también si el anuncio no tenía fotos
        if not settings.cv_keep_photos:
            delete_local_images(source, source_listing_id)
        _mark_without_photos(listing_id)
        return {"listing_id": listing_id, "status": "no_images", "analyzed": 0, "failed": 0}
    paths_by_url = {image["url"]: image["local_path"] for image in local["images"]}

    # Exterior e interior tienen su propio detector; motor, documentos y otras
    # fotos no se miran más.
    damage_results: dict[str, PhotoAnalysisResult] = {}
    vectors: dict[str, list] = {"exterior": [], "interior": []}
    skipped_scenes = 0
    failed = 0

    for url, image_path in paths_by_url.items():
        try:
            # Primero clasificar escena (exterior/interior/motor/otro)
            scene, _scene_prob = analyzer.classify_scene(image_path)

            if scene == "exterior":
                damage_results[url] = analyze_image_file(analyzer, image_path)
            elif scene == "interior":
                damage_results[url] = analyzer.classify_interior(image_path)
            else:
                skipped_scenes += 1
            if scene in vectors:
                vectors[scene].append(analyzer.encode(image_path))
        except Exception as exc:  # noqa: BLE001
            failed += 1
            logger.warning("Análisis CV fallido para %s: %s", url, exc)

    if not settings.cv_keep_photos:
        delete_local_images(source, source_listing_id)

    analyses = list(damage_results.values())
    photo_signals = aggregate_photo_signals(analyses)
    if photo_signals is None and paths_by_url and not failed:
        photo_signals = without_photos(None)  # ninguna es del coche: no repetir
    if photo_signals is not None:
        photo_signals["value"] = photo_value(vectors["exterior"], vectors["interior"])
        photo_signals["value_version"] = PHOTO_VALUE_VERSION

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)

        # Solo las fotos con algún aviso, y solo las de este análisis: una fila por cada foto
        # sana llenaba la base de datos sin decir nada que no esté en `photo_signals`.
        db.execute(delete(PhotoAnalysis).where(PhotoAnalysis.listing_id == listing_id))
        for url, result in damage_results.items():
            if is_warning(result.label):
                db.add(
                    PhotoAnalysis(
                        listing_id=listing_id,
                        image_url=url,
                        local_path=paths_by_url[url] if settings.cv_keep_photos else None,
                        label=result.label,
                        probability=Decimal(str(result.probability)),
                        model_version=analyzer.model_version,
                        analyzed_at=now,
                    )
                )

        latest = _latest_snapshot(db, listing_id)
        listing = db.get(Listing, listing_id)
        text_signals = (listing.text_signals if listing is not None else None) or (
            latest.condition_signals if latest is not None else None
        )
        risk, needs_review = evaluate_damage_risk(photo_signals, text_signals)
        if listing is not None:
            listing.photo_signals = photo_signals
            listing.risk_score = Decimal(str(risk))
            listing.needs_review = needs_review

        db.commit()
        logger.info(
            "images.analyze: listing %s -> %s fotos, %s escenas saltadas, %s fallidas, damage=%s, needs_review=%s",
            listing_id,
            len(analyses),
            skipped_scenes,
            failed,
            bool(photo_signals and photo_signals["has_visible_damage"]),
            needs_review,
        )
        return {
            "listing_id": listing_id,
            "source": source,
            "status": "done",
            "analyzed": len(analyses),
            "skipped_scenes": skipped_scenes,
            "failed": failed,
            "has_visible_damage": bool(photo_signals and photo_signals["has_visible_damage"]),
            "needs_review": needs_review,
            "risk_score": risk,
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@celery_app.task(name="images.analyze_pending")
def analyze_pending_listings(limit: int = settings.cv_listings_per_run) -> dict:
    """Encola los anuncios sin la nota de fotos actual: activos primero, luego el histórico.

    Después de los activos sin nota van los que han cambiado de fotos y los que miró un
    detector de daños anterior: conservan la nota, que cuenta para el precio, hasta que les toque.

    En 0,2 vCPU salen unos 460 coches por hora; lo que no dé tiempo a mirar caduca
    y se vuelve a encolar en el turno siguiente.
    """
    if not settings.cv_enabled:
        return {"status": "cv_disabled", "enqueued": 0}
    try:
        get_vision_analyzer()
    except VisionUnavailableError:
        return {"status": "cv_unavailable", "enqueued": 0}

    db = SessionLocal()
    active = Listing.status == ListingStatus.ACTIVE
    unvalued = (
        func.coalesce(Listing.photo_signals["value_version"].astext, "") != PHOTO_VALUE_VERSION
    )
    outdated = or_(
        Listing.photo_signals["model_version"].astext != MODEL_VERSION,
        Listing.photo_signals["photos_outdated"].astext == "true",
    )
    try:
        candidates = db.scalars(
            select(Listing.id)
            .where(
                or_(unvalued, active & outdated),
                Listing.duplicate_of_id.is_(None),
            )
            .order_by(
                active.desc(),
                unvalued.desc(),
                Listing.cross_border_margin.desc().nullslast(),
                Listing.id.desc(),
            )
            .limit(limit)
        ).all()
    finally:
        db.close()

    for i in range(0, len(candidates), _PHOTO_BATCH):
        analyze_images_batch.apply_async(
            (candidates[i : i + _PHOTO_BATCH],), expires=_PENDING_EXPIRES
        )
    logger.info("images.analyze_pending: %s listings encolados", len(candidates))
    return {"status": "enqueued", "enqueued": len(candidates)}


@celery_app.task(name="status.update_listings")
def update_listing_status() -> dict:
    """Deja de ofrecer los anuncios que llevan días sin aparecer y borra los que ya no caben."""
    db = SessionLocal()
    try:
        stale = mark_unseen_as_stale(db)
        db.commit()
        return {"stale": stale, **free_space(db)}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@celery_app.task(name="text.reanalyze_source")
def reanalyze_source_text(source: str = "coches_net") -> dict:
    """Marca para releer las fichas de una fuente: `text.enrich_pending` las lee con su cupo."""
    with SessionLocal() as db:
        marked = db.execute(
            update(Listing)
            .where(
                Listing.source == source,
                Listing.status == ListingStatus.ACTIVE,
                Listing.is_historical.is_(False),
                Listing.text_signals.is_not(None),
            )
            .values(
                text_signals=Listing.text_signals.concat(
                    func.jsonb_build_object("detail_outdated", True)
                )
            )
            .execution_options(synchronize_session=False)
        ).rowcount
        db.commit()
    return {"source": source, "marked": marked}


@celery_app.task(name="score.bargains")
def score_bargains() -> dict:
    """Valora todos los anuncios: modelos por país, europeo e importación."""
    db = SessionLocal()
    try:
        reanalyzed = reanalyze_stored_text(db)
        db.commit()
        result = score_all(db) | {"reanalyzed": reanalyzed}
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _push_new(db, last_id: int) -> int:
    """Avisa al móvil de cada cuenta con lo que se le acaba de notificar."""
    rows = db.execute(
        select(AlertPreference.user_key, Notification)
        .join(Notification, Notification.preference_id == AlertPreference.id)
        .where(
            Notification.id > last_id,
            AlertPreference.user_key.in_(select(PushSubscription.user_key)),
        )
    )
    new: dict[str, list[Notification]] = {}
    for user_key, notification in rows:
        new.setdefault(user_key, []).append(notification)
    return sum(push.send(db, user_key, push.summary(items)) for user_key, items in new.items())


@celery_app.task(name="alerts.evaluate")
def evaluate_alerts_task() -> dict:
    """Fase 10: genera notificaciones y envía emails para los que cumplen las preferencias."""
    started = time.monotonic()
    db = SessionLocal()
    try:
        last_id = db.scalar(select(func.max(Notification.id))) or 0
        result = EvalResult()
        for user_key in db.scalars(select(User.email)).all():
            result += evaluate_alerts(db, user_key)
        emails_sent = 0
        emails_failed = 0

        if result.notified > 0:
            new_notifs = db.scalars(
                select(Notification)
                .join(AlertPreference, AlertPreference.id == Notification.preference_id)
                .where(
                    Notification.id > last_id,
                    AlertPreference.user_key == alert_mailbox(),
                    AlertPreference.notify_email.is_(True),
                )
                .order_by(Notification.id.desc())
            ).all()
            for n in new_notifs:
                if send_deal_email(n.title, n.body or {}):
                    n.status = NotificationStatus.SENT.value
                    emails_sent += 1
                else:
                    emails_failed += 1

        db.commit()
        # Después de guardar: si el envío falla, los avisos siguen en la campana.
        pushes_sent = _push_new(db, last_id) if result.notified > 0 else 0
        duration_ms = int((time.monotonic() - started) * 1000)
        logger.info(
            "alerts.evaluate: revisados=%s matched=%s notificados=%s dedup=%s "
            "emails_sent=%s emails_failed=%s pushes_sent=%s (%s ms)",
            result.checked,
            result.matched,
            result.notified,
            result.deduped,
            emails_sent,
            emails_failed,
            pushes_sent,
            duration_ms,
        )
        return {
            "checked": result.checked,
            "matched": result.matched,
            "notified": result.notified,
            "deduped": result.deduped,
            "emails_sent": emails_sent,
            "emails_failed": emails_failed,
            "pushes_sent": pushes_sent,
            "duration_ms": duration_ms,
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
