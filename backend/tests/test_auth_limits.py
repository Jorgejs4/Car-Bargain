"""Límite de intentos y claves de desarrollo en producción."""

import pytest
from app.api.routes import auth
from app.core.config import Settings
from app.main import app
from app.services.rate_limit import AttemptLimiter
from fastapi.testclient import TestClient

client = TestClient(app)
REMOTE = "postgresql://u:p@ep-algo.neon.tech/neondb"


@pytest.fixture(autouse=True)
def _short_limits(monkeypatch):
    monkeypatch.setattr(auth, "failed_logins", AttemptLimiter(3, 900))
    monkeypatch.setattr(auth, "registrations", AttemptLimiter(3, 900))


def _login(email: str, password: str) -> int:
    return client.post("/api/v1/auth/login", json={"email": email, "password": password}).status_code


def test_login_stops_after_too_many_failures() -> None:
    for email in ("a@example.com", "b@example.com"):
        body = {"email": email, "password": "correcta-123"}
        assert client.post("/api/v1/auth/register", json=body).status_code == 201

    assert [_login("a@example.com", "incorrecta") for _ in range(2)] == [401, 401]
    assert _login("a@example.com", "correcta-123") == 200  # acertar borra los fallos
    assert [_login("A@example.com", "incorrecta") for _ in range(3)] == [401, 401, 401]
    assert _login("a@example.com", "correcta-123") == 429
    assert _login("b@example.com", "correcta-123") == 200


def test_registrations_are_limited() -> None:
    codes = [
        client.post(
            "/api/v1/auth/register", json={"email": f"r{i}@example.com", "password": "correcta-123"}
        ).status_code
        for i in range(4)
    ]
    assert codes == [201, 201, 201, 429]


def test_simultaneous_registration_is_a_conflict(monkeypatch) -> None:
    body = {"email": "doble@example.com", "password": "correcta-123"}
    assert client.post("/api/v1/auth/register", json=body).status_code == 201
    monkeypatch.setattr(auth, "find_user", lambda *_: None)  # aún no se veía la otra cuenta
    assert client.post("/api/v1/auth/register", json=body).status_code == 409


def test_attempts_expire(monkeypatch) -> None:
    now = [0.0]
    monkeypatch.setattr("app.services.rate_limit.time.monotonic", lambda: now[0])
    limiter = AttemptLimiter(1, 60)
    limiter.add("x")
    assert limiter.blocked("x")
    now[0] = 61
    assert not limiter.blocked("x")
    assert not limiter._attempts


def test_remote_database_needs_own_secrets() -> None:
    dev = {"secret_key": "dev-secret-change-me", "internal_api_key": "dev-internal-key-change-me"}
    settings = Settings(_env_file=None, database_url=REMOTE, **dev)
    assert settings.uses_remote_database
    with pytest.raises(ValueError, match="SECRET_KEY"):
        settings.require_own_secrets()
    Settings(
        _env_file=None, database_url=REMOTE, secret_key="s", internal_api_key="k"
    ).require_own_secrets()
    assert not Settings(_env_file=None, database_url="postgresql://u:p@localhost/x").uses_remote_database
