"""Señal de vida del worker, guardada en Redis.

Preguntar al worker en directo no funciona: consulta la cola cada 60 segundos para
no agotar el plan gratuito de Upstash, así que casi nunca contesta a tiempo. En su
lugar, él anota cuándo trabajó por última vez y cómo fue la última búsqueda.
"""

import json
import logging
import time
from datetime import datetime, timedelta, timezone

import redis

from app.core.config import settings

logger = logging.getLogger(__name__)

SOURCES = ("autoscout24", "coches_net")
_ACTIVITY_KEY = "worker:last_activity"
_LAST_RUN_KEY_TEMPLATE = "scraper:{}:last_run"
_KEEP_SECONDS = 7 * 24 * 3600
_NOTE_EVERY_SECONDS = 300  # cada escritura gasta un comando de los 500.000 al mes
# Entre el final de un turno y el principio del siguiente pasan unas 5 horas.
_MAX_SILENCE = timedelta(hours=6, minutes=30)

_last_note: float | None = None


def _client() -> redis.Redis:
    return redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)


def _save(key: str, value: dict) -> None:
    """Fail-open: sin Redis se pierde la señal, no el trabajo."""
    try:
        _client().set(key, json.dumps(value), ex=_KEEP_SECONDS)
    except redis.RedisError:
        logger.warning("No se pudo guardar %s en Redis", key)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def note_activity(task_name: str) -> None:
    """Anota que el worker acaba de terminar una tarea, como mucho cada 5 minutos."""
    global _last_note
    now = time.monotonic()
    if _last_note is not None and now - _last_note < _NOTE_EVERY_SECONDS:
        return
    _last_note = now
    _save(_ACTIVITY_KEY, {"at": _now(), "task": task_name})


def publish_last_run(summary: dict, source: str) -> None:
    _save(_LAST_RUN_KEY_TEMPLATE.format(source), summary | {"finished_at": _now()})


def read_status() -> dict:
    """Estado público del worker. Lanza `redis.RedisError` si Redis no responde."""
    keys = [_ACTIVITY_KEY, *(_LAST_RUN_KEY_TEMPLATE.format(source) for source in SOURCES)]
    activity, *runs = [json.loads(value) if value else None for value in _client().mget(keys)]
    online = bool(activity) and (
        datetime.now(timezone.utc) - datetime.fromisoformat(activity["at"]) <= _MAX_SILENCE
    )
    shown = ("finished_at", "listings", "listings_created", "error")
    return {
        "online": online,
        "last_activity_at": activity["at"] if activity else None,
        "last_task": activity["task"] if activity else None,
        "sources": {
            source: {name: run.get(name) for name in shown} if run else None
            for source, run in zip(SOURCES, runs, strict=True)
        },
    }
