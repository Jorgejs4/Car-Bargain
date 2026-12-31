import sys
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.core.config import settings
from celery import Celery
from celery.schedules import crontab


def _celery_redis_url(url: str) -> str:
    """Añade la opción TLS requerida por Upstash/Redis sobre rediss://."""
    if not url.lower().startswith("rediss://"):
        return url
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query.setdefault("ssl_cert_reqs", "CERT_REQUIRED")
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


REDIS_URL = _celery_redis_url(settings.redis_url)

celery_app = Celery(
    "car_bargains",
    broker=REDIS_URL,
    backend=REDIS_URL,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="Europe/Madrid",
    enable_utc=True,
    # Upstash gratis: 500.000 comandos al mes. Celery pregunta a la cola cada
    # segundo (2,6 millones al mes); la espera larga recibe la tarea igual de rápido.
    # La segunda opción revisa cada 10 minutos, y no cada 100 segundos, si hay tareas a medias.
    broker_transport_options={"polling_interval": 60, "unacked_restore_interval": 60},
    # El canal para `celery inspect` y `control` nadie lo usa y obliga a preguntar a
    # Redis cada minuto: sin él, el gasto en reposo baja de unos 4,6 a 1,6 comandos.
    worker_enable_remote_control=False,
)

# Red de seguridad: si una tarea lleva el proceso más allá de esto, Celery lo
# cambia por uno nuevo al terminarla. De los 512 MB del servidor, otros 150 son
# del proceso principal y el reloj. El valor cuenta también unos 90 MB del modelo
# de fotos, que Linux libera si falta sitio. Windows no sabe medirlo.
if sys.platform != "win32":
    celery_app.conf.worker_max_memory_per_child = 400_000  # KB

# Cuatro turnos al día, con las tareas juntas. Neon se apaga tras 5 minutos sin
# consultas: con tareas cada 15 minutos no llegaba a hacerlo y agotaba el plan
# gratuito. Los precios de anuncios no cambian tan rápido como para necesitarlo.
_HOURS = "0,6,12,18"

# El disco del worker es de 1 GB y nada borra el HTML: solo se guarda si hay R2.
_SAVE_RAW = bool(settings.r2_endpoint)

celery_app.conf.beat_schedule = {
    "scrape-autoscout24": {
        "task": "scrape.autoscout24",
        "schedule": crontab(hour=_HOURS, minute=0),
        "kwargs": {"max_pages": settings.scraper_pages, "save_raw_response": _SAVE_RAW},
    },
    "scrape-autoscout24-spain": {
        "task": "scrape.autoscout24_spain",
        "schedule": crontab(hour=_HOURS, minute=20),
    },
    # Al final del turno: si el portal se cansa, los anuncios ya están leídos.
    "market-census": {
        "task": "scrape.market_census",
        "schedule": crontab(hour=_HOURS, minute=25),
    },
    "scrape-coches-net": {
        "task": "scrape.coches_net",
        "schedule": crontab(hour=_HOURS, minute=5),
        "kwargs": {"save_raw_response": _SAVE_RAW},
    },
    "enrich-pending-text": {
        "task": "text.enrich_pending",
        "schedule": crontab(hour=_HOURS, minute=10),
    },
    "analyze-pending-images": {
        "task": "images.analyze_pending",
        "schedule": crontab(hour=_HOURS, minute=15),
    },
    "mark-unseen": {
        "task": "status.update_listings",
        "schedule": crontab(hour="1,7,13,19", minute=0),
    },
    # Después de leer fichas y fotos, que descartan averías y desperfectos.
    "score-bargains": {
        "task": "score.bargains",
        "schedule": crontab(hour="1,7,13,19", minute=1),
    },
    "alerts": {
        "task": "alerts.evaluate",
        "schedule": crontab(hour="1,7,13,19", minute=5),
    },
}

# Si el worker está parado, las tareas de cada turno caducan antes del siguiente:
# al volver no se encuentra semanas de trabajo repetido.
for _entry in celery_app.conf.beat_schedule.values():
    _entry["options"] = {"expires": 5 * 3600}

if settings.scraper_scheduler.lower() == "github":
    for _name in (
        "scrape-autoscout24",
        "scrape-autoscout24-spain",
        "market-census",
        "scrape-coches-net",
    ):
        celery_app.conf.beat_schedule.pop(_name, None)

celery_app.autodiscover_tasks(["workers"])
