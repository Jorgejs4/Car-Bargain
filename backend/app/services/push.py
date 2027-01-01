"""Avisos al móvil con Web Push: gratis, sin cuentas de terceros ni claves que configurar.

La clave con la que se firman se crea sola la primera vez y se guarda en la base, así
que la API y el worker usan la misma. Cada ronda manda como mucho un aviso por
dispositivo, que resume las novedades.
"""

import base64
import ipaddress
import json
import logging
import socket
from urllib.parse import urlsplit

import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import Notification, PushKey, PushSubscription

logger = logging.getLogger(__name__)

# Si el móvil está apagado, el servicio de avisos lo guarda hasta que vuelva.
_TTL_SECONDS = 24 * 3600
_TIMEOUT_SECONDS = 10


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _private_key(session: Session) -> str:
    stored = session.scalar(select(PushKey.private_key))
    if stored:
        return stored
    number = ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value
    # Si dos procesos la crean a la vez, gana la primera.
    session.execute(
        insert(PushKey).values(id=1, private_key=_b64(number.to_bytes(32, "big"))).on_conflict_do_nothing()
    )
    session.commit()
    return session.scalar(select(PushKey.private_key))


def public_key(session: Session) -> str:
    """La clave que necesita el navegador para suscribirse."""
    raw = base64.urlsafe_b64decode(_private_key(session) + "=")
    key = ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1()).public_key()
    return _b64(
        key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    )


def is_public_endpoint(endpoint: str) -> bool:
    """La dirección la da el navegador y el servidor le escribe: nunca a la red interna."""
    try:
        parts = urlsplit(endpoint)
        if parts.scheme != "https" or parts.port not in (None, 443) or not parts.hostname:
            return False
        addresses = socket.getaddrinfo(parts.hostname, 443, proto=socket.IPPROTO_TCP)
        return all(ipaddress.ip_address(address[4][0]).is_global for address in addresses)
    except (OSError, ValueError):
        return False


def _post(subscription: PushSubscription, payload: str, private_key: str) -> None:
    # Se importa aquí: solo hace falta al enviar, y la memoria del servidor es justa.
    from pywebpush import webpush

    with requests.Session() as http:
        http.max_redirects = 0
        webpush(
            subscription_info={
                "endpoint": subscription.endpoint,
                "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
            },
            data=payload,
            vapid_private_key=private_key,
            vapid_claims={"sub": settings.push_contact},
            ttl=_TTL_SECONDS,
            timeout=_TIMEOUT_SECONDS,
            requests_session=http,
        )


def send(session: Session, user_key: str, message: dict) -> int:
    """Manda un aviso a los dispositivos de la cuenta; devuelve a cuántos ha llegado."""
    subscriptions = session.scalars(
        select(PushSubscription).where(PushSubscription.user_key == user_key)
    ).all()
    if not subscriptions:
        return 0
    private_key = _private_key(session)
    payload = json.dumps(message, ensure_ascii=False)
    sent, gone = 0, []
    for subscription in subscriptions:
        try:
            if not is_public_endpoint(subscription.endpoint):
                continue
            _post(subscription, payload, private_key)
            sent += 1
        except Exception as error:  # noqa: BLE001 - un fallo no deja sin aviso a los demás
            status = getattr(getattr(error, "response", None), "status_code", None)
            if status in (404, 410):  # el navegador ha anulado la suscripción
                gone.append(subscription.id)
            else:
                logger.warning("No se pudo avisar al dispositivo %s: %s", subscription.id, status or type(error).__name__)
    if gone:
        session.execute(delete(PushSubscription).where(PushSubscription.id.in_(gone)))
        session.commit()
    return sent


def _euros(value: float) -> str:
    return f"{value:,.0f} €".replace(",", ".")


def summary(notifications: list[Notification]) -> dict:
    """Un solo aviso: el coche más interesante y cuántos más hay."""

    def interest(notification: Notification) -> tuple:
        body = notification.body or {}
        # Primero lo que la cuenta sigue (favoritos y búsquedas), luego por margen.
        return body.get("kind") != "deal", body.get("net_margin") or 0

    best = max(notifications, key=interest)
    body = best.body or {}
    details = []
    if body.get("price") is not None:
        before = f" (antes {_euros(body['old_price'])})" if body.get("old_price") else ""
        details.append(_euros(body["price"]) + before)
    if (body.get("net_margin") or 0) > 0:
        details.append(f"{_euros(body['net_margin'])} netos")
    more = len(notifications) - 1
    if more:
        details.append(f"y {more} más en la campana")
    title = "Baja de precio" if body.get("kind") == "price_drop" else "Coche nuevo para ti"
    return {
        "title": f"{title}: {best.title}",
        "body": " · ".join(details),
        "url": f"/listings/{best.listing_id}",
    }
