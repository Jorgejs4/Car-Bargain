"""Avisos al móvil: suscripción, envío y limpieza de dispositivos."""

import json
from types import SimpleNamespace

import pytest
import requests
from app.main import app
from app.models import AlertPreference, Notification, PushSubscription, User
from app.services import push
from app.services.auth import create_access_token
from fastapi.testclient import TestClient
from sqlalchemy import select
from workers import tasks

from tests import helpers

client = TestClient(app)
BASE = "/api/v1/users/me/push"
DEVICE = {"endpoint": "https://push.example.com/abc", "keys": {"p256dh": "BPk", "auth": "c2Vj"}}


def _login(db, email="ana@example.com") -> dict:
    user = User(email=email, password_hash="x")
    db.add(user)
    db.commit()
    return {"Authorization": f"Bearer {create_access_token(user)}"}


def _resolves_to(monkeypatch, ip: str) -> None:
    # Solo para `push`: parchear `socket` entero dejaría sin base de datos a los tests.
    fake = SimpleNamespace(getaddrinfo=lambda *a, **k: [(2, 1, 6, "", (ip, 443))], IPPROTO_TCP=6)
    monkeypatch.setattr(push, "socket", fake)


@pytest.fixture()
def sent(monkeypatch) -> list:
    """Sustituye el envío real; cada elemento es (endpoint, mensaje)."""
    _resolves_to(monkeypatch, "8.8.8.8")
    messages = []
    monkeypatch.setattr(push, "_post", lambda sub, payload, key: messages.append((sub.endpoint, json.loads(payload))))
    return messages


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "key"), ("POST", "subscriptions"), ("POST", "unsubscribe"), ("POST", "test")],
)
def test_requires_login(committed_session, method, path) -> None:
    assert client.request(method, f"{BASE}/{path}", json=DEVICE).status_code == 401


def test_the_key_is_created_once(committed_session) -> None:
    headers = _login(committed_session)
    first = client.get(f"{BASE}/key", headers=headers).json()["public_key"]
    assert len(first) == 87  # punto P-256 sin comprimir en base64url
    assert client.get(f"{BASE}/key", headers=headers).json()["public_key"] == first


@pytest.mark.parametrize(
    ("endpoint", "ip"),
    [
        ("http://push.example.com/a", "8.8.8.8"),
        ("https://push.example.com:8000/a", "8.8.8.8"),
        ("https://intranet.example.com/a", "10.0.0.1"),
        ("https://metadata.example.com/a", "169.254.169.254"),
    ],
)
def test_rejects_addresses_that_are_not_public_https(committed_session, monkeypatch, endpoint, ip) -> None:
    _resolves_to(monkeypatch, ip)
    response = client.post(f"{BASE}/subscriptions", json=DEVICE | {"endpoint": endpoint}, headers=_login(committed_session))
    assert response.status_code == 422


def test_subscribe_test_and_unsubscribe(committed_session, sent) -> None:
    ana, eva = _login(committed_session), _login(committed_session, "eva@example.com")
    assert client.post(f"{BASE}/subscriptions", json=DEVICE, headers=ana).status_code == 204
    assert client.post(f"{BASE}/test", headers=ana).json() == {"sent": 1}
    assert client.post(f"{BASE}/test", headers=eva).json() == {"sent": 0}
    # Otra cuenta no puede quitar el dispositivo; si lo activa ella, pasa a ser suyo.
    client.post(f"{BASE}/unsubscribe", json=DEVICE, headers=eva)
    assert client.post(f"{BASE}/test", headers=ana).json() == {"sent": 1}
    client.post(f"{BASE}/subscriptions", json=DEVICE, headers=eva)
    assert client.post(f"{BASE}/test", headers=ana).json() == {"sent": 0}
    client.post(f"{BASE}/unsubscribe", json=DEVICE, headers=eva)
    assert committed_session.scalars(select(PushSubscription)).all() == []


@pytest.mark.parametrize(("status", "remaining"), [(410, 0), (404, 0), (500, 1)])
def test_only_cancelled_devices_are_forgotten(committed_session, monkeypatch, status, remaining) -> None:
    headers = _login(committed_session)
    _resolves_to(monkeypatch, "8.8.8.8")
    client.post(f"{BASE}/subscriptions", json=DEVICE, headers=headers)

    def fail(*_):
        response = requests.Response()
        response.status_code = status
        raise requests.HTTPError(response=response)

    monkeypatch.setattr(push, "_post", fail)
    assert client.post(f"{BASE}/test", headers=headers).json() == {"sent": 0}
    committed_session.expire_all()
    assert len(committed_session.scalars(select(PushSubscription)).all()) == remaining


def test_a_round_sends_one_summary_even_with_the_bell_off(committed_session, sent) -> None:
    headers = _login(committed_session)
    client.post(f"{BASE}/subscriptions", json=DEVICE, headers=headers)
    committed_session.add(AlertPreference(user_key="ana@example.com", notify_web=False))
    for margin in (900, 3000):
        listing = helpers.make_listing(committed_session, vehicle=helpers.make_vehicle(committed_session))
        listing.net_margin = margin
        listing.text_signals = {"deal_eligible": True}
        helpers.make_snapshot(committed_session, listing, price=10000)
    committed_session.commit()
    best = listing.id

    assert tasks.evaluate_alerts_task()["pushes_sent"] == 1
    [(endpoint, message)] = sent
    assert endpoint == DEVICE["endpoint"]
    assert message["url"] == f"/listings/{best}"
    assert message["body"] == "10.000 € · 3.000 € netos · y 1 más en la campana"
    assert len(committed_session.scalars(select(Notification)).all()) == 2

    # Sin novedades no se vuelve a molestar.
    assert tasks.evaluate_alerts_task()["pushes_sent"] == 0
    assert len(sent) == 1


def test_real_encryption_and_no_redirects(committed_session, monkeypatch) -> None:
    """El envío de verdad, interceptando solo la red."""
    import base64
    import os

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    device_key = ec.generate_private_key(ec.SECP256R1()).public_key()
    point = device_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    requested = []

    def fake_send(self, request, **_):
        requested.append(request)
        response = requests.Response()
        response.status_code, response.url, response.request = 201, request.url, request
        response._content = b""
        return response

    _resolves_to(monkeypatch, "8.8.8.8")
    monkeypatch.setattr(requests.Session, "send", fake_send)
    headers = _login(committed_session)
    keys = {"p256dh": b64(point), "auth": b64(os.urandom(16))}
    client.post(f"{BASE}/subscriptions", json=DEVICE | {"keys": keys}, headers=headers)
    assert client.post(f"{BASE}/test", headers=headers).json() == {"sent": 1}
    [request] = requested
    assert request.headers["Authorization"].startswith("vapid ")
    assert request.headers["ttl"] == "86400"
    assert b"funcionan" not in request.body
