"""Entrar con Google. La firma la comprueba la librería de Google; aquí se sustituye."""

import pytest
from app.api.routes import auth
from app.core.config import settings
from app.main import app
from app.services import google_auth
from app.services.rate_limit import AttemptLimiter
from fastapi.testclient import TestClient
from google.auth.exceptions import TransportError

client = TestClient(app)


@pytest.fixture(autouse=True)
def _google(monkeypatch):
    monkeypatch.setattr(settings, "google_client_id", "id-de-prueba")
    monkeypatch.setattr(auth, "registrations", AttemptLimiter(30, 900))


def _claims(monkeypatch, **claims):
    def fake(token, request, audience):
        assert audience == "id-de-prueba"
        return {"email_verified": True, **claims}

    monkeypatch.setattr(google_auth.id_token, "verify_oauth2_token", fake)


def _enter():
    return client.post("/api/v1/auth/google", json={"credential": "token"})


def test_creates_one_account_without_password(committed_session, monkeypatch) -> None:
    _claims(monkeypatch, email="Ana@gmail.com")
    first, second = _enter(), _enter()
    assert first.status_code == second.status_code == 200
    assert first.json()["user"]["id"] == second.json()["user"]["id"]
    token = first.json()["access_token"]
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["email"] == "ana@gmail.com"
    body = {"email": "ana@gmail.com", "password": "google-123"}
    assert client.post("/api/v1/auth/login", json=body).status_code == 401


def _password_account(monkeypatch, body) -> str:
    """Cuenta anterior a Google: se registra con el acceso sin configurar."""
    monkeypatch.setattr(settings, "google_client_id", None)
    response = client.post("/api/v1/auth/register", json=body)
    assert response.status_code == 201
    monkeypatch.setattr(settings, "google_client_id", "id-de-prueba")
    return response.json()["access_token"]


def _me(token: str) -> int:
    return client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code


def test_new_accounts_only_with_google(committed_session) -> None:
    body = {"email": "ajeno@empresa.com", "password": "correcta-123"}
    assert client.post("/api/v1/auth/register", json=body).status_code == 403
    assert client.post("/api/v1/auth/login", json=body).status_code == 401


def test_google_owner_takes_the_account_back(committed_session, monkeypatch) -> None:
    body = {"email": "ana@gmail.com", "password": "correcta-123"}
    old = _password_account(monkeypatch, body)
    assert _me(old) == 200

    _claims(monkeypatch, email="ana@gmail.com")
    entered = _enter()
    assert entered.status_code == 200
    assert _me(entered.json()["access_token"]) == 200
    assert _me(old) == 401
    assert client.post("/api/v1/auth/login", json=body).status_code == 401


@pytest.mark.parametrize(("extra", "code"), [({}, 409), ({"hd": "empresa.com"}, 200)])
def test_existing_account_needs_google_to_own_the_email(committed_session, monkeypatch, extra, code) -> None:
    body = {"email": "ana@empresa.com", "password": "correcta-123"}
    old = _password_account(monkeypatch, body)
    _claims(monkeypatch, email="ana@empresa.com", **extra)
    assert _enter().status_code == code
    # Si Google no responde del correo, la cuenta queda como estaba.
    kept = 200 if code == 409 else 401
    assert _me(old) == kept
    assert client.post("/api/v1/auth/login", json=body).status_code == kept


def test_rejects_bad_tokens(committed_session, monkeypatch) -> None:
    _claims(monkeypatch, email="ana@gmail.com", email_verified=False)
    assert _enter().status_code == 401

    for error, code in ((ValueError("firma"), 401), (TransportError("sin red"), 503)):
        def fail(*_, error=error):
            raise error

        monkeypatch.setattr(google_auth.id_token, "verify_oauth2_token", fail)
        assert _enter().status_code == code


def test_disabled_without_client_id(monkeypatch) -> None:
    monkeypatch.setattr(settings, "google_client_id", None)
    assert client.get("/api/v1/auth/google").json() == {"client_id": None}
    assert _enter().status_code == 404
