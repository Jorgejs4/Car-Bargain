"""Favoritos, búsquedas y avisos: cada cuenta ve solo lo suyo."""

import pytest
from app.core.config import settings
from app.main import app
from app.models import AlertPreference, Notification, User
from app.services.auth import create_access_token
from fastapi.testclient import TestClient
from sqlalchemy import select
from workers import tasks

from tests import helpers

client = TestClient(app)


def _login(db, email: str) -> dict:
    user = User(email=email, password_hash="x")
    db.add(user)
    db.commit()
    return {"Authorization": f"Bearer {create_access_token(user)}"}


def _seed_listing(db, **kwargs):
    listing = helpers.make_listing(db, vehicle=helpers.make_vehicle(db), **kwargs)
    listing.net_margin = 2000
    helpers.make_snapshot(db, listing, price=10000)
    db.commit()
    return listing


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "preferences"),
        ("PUT", "preferences"),
        ("POST", "preferences/evaluate"),
        ("GET", "notifications"),
        ("POST", "notifications/1/read"),
        ("GET", "favorites"),
        ("POST", "favorites/1"),
        ("DELETE", "favorites/1"),
        ("GET", "saved-searches"),
        ("POST", "saved-searches"),
        ("PATCH", "saved-searches/1"),
        ("DELETE", "saved-searches/1"),
    ],
)
def test_personal_data_requires_login(committed_session, method, path) -> None:
    body = {"name": "Golf", "filters": {}} if method in {"PUT", "POST"} else None
    response = client.request(method, f"/api/v1/users/me/{path}", json=body)
    assert response.status_code == 401


def test_token_of_deleted_user_is_rejected(committed_session) -> None:
    headers = _login(committed_session, "ana@example.com")
    committed_session.delete(committed_session.scalar(select(User)))
    committed_session.commit()
    assert client.get("/api/v1/users/me/favorites", headers=headers).status_code == 401


def test_each_account_sees_only_its_own_data(committed_session) -> None:
    listing = _seed_listing(committed_session)
    ana = _login(committed_session, "ana@example.com")
    luis = _login(committed_session, "luis@example.com")
    base = "/api/v1/users/me"

    assert client.post(f"{base}/favorites/{listing.id}", headers=ana).status_code == 200
    search = client.post(f"{base}/saved-searches", headers=ana, json={"name": "Golf", "filters": {}}).json()

    assert client.get(f"{base}/favorites", headers=luis).json() == []
    assert client.get(f"{base}/saved-searches", headers=luis).json() == []
    assert client.delete(f"{base}/saved-searches/{search['id']}", headers=luis).status_code == 404
    url = f"{base}/saved-searches/{search['id']}"
    assert client.patch(url, headers=luis, json={"notify": False}).status_code == 404
    assert (search["notify"], client.patch(url, headers=ana, json={"notify": False}).json()["notify"]) == (
        True,
        False,
    )
    client.delete(f"{base}/favorites/{listing.id}", headers=luis)
    assert len(client.get(f"{base}/favorites", headers=ana).json()) == 1


def test_alert_task_emails_only_the_mailbox_owner(committed_session, monkeypatch) -> None:
    """El buzón SMTP es único: solo recibe los avisos de la cuenta con ese email."""
    _seed_listing(committed_session, text_signals={"deal_eligible": True})
    for email in ("duena@example.com", "otra@example.com"):
        _login(committed_session, email)
        committed_session.add(AlertPreference(user_key=email, notify_email=True))
    # Fila heredada de cuando no había cuentas: nadie puede leer sus avisos.
    committed_session.add(AlertPreference(user_key="me", notify_email=True))
    committed_session.commit()
    monkeypatch.setattr(settings, "alert_email_to", "Duena@example.com")
    sent = []
    monkeypatch.setattr(tasks, "send_deal_email", lambda title, body: sent.append(title) or True)

    tasks.evaluate_alerts_task()

    committed_session.expire_all()
    owners = committed_session.scalars(
        select(AlertPreference.user_key).join(Notification, Notification.preference_id == AlertPreference.id)
    ).all()
    assert sorted(owners) == ["duena@example.com", "otra@example.com"]
    assert len(sent) == 1


def test_manual_evaluation_emails_only_the_mailbox_owner(committed_session, monkeypatch) -> None:
    _seed_listing(committed_session, text_signals={"deal_eligible": True})
    owner = _login(committed_session, "duena@example.com")
    other = _login(committed_session, "otra@example.com")
    monkeypatch.setattr(settings, "alert_email_to", "duena@example.com")
    monkeypatch.setattr("app.api.routes.users.send_deal_email", lambda title, body: True)

    def evaluate(headers) -> int:
        client.put("/api/v1/users/me/preferences", headers=headers, json={"notify_email": True})
        return client.post("/api/v1/users/me/preferences/evaluate", headers=headers).json()["emails_sent"]

    assert evaluate(other) == 0
    assert evaluate(owner) == 1


def test_register_rejects_email_longer_than_user_key(committed_session) -> None:
    payload = {"email": "a" * 60 + "@example.com", "password": "clave-de-prueba"}
    assert client.post("/api/v1/auth/register", json=payload).status_code == 422


def test_own_searches_come_before_general_deals(committed_session) -> None:
    """Una ronda crea muchos avisos a la vez; los pedidos expresamente no quedan tapados."""
    db = committed_session
    ana = _login(db, "ana@example.com")
    listing = _seed_listing(db)
    pref = AlertPreference(user_key="ana@example.com")
    db.add(pref)
    db.flush()
    for event, kind in (("a", "search"), ("b", "deal"), ("c", "price_drop"), ("d", "deal")):
        db.add(
            Notification(
                preference_id=pref.id, listing_id=listing.id, event=event, title="x", body={"kind": kind}
            )
        )
    db.commit()
    kinds = [n["body"]["kind"] for n in client.get("/api/v1/users/me/notifications", headers=ana).json()]
    assert kinds == ["price_drop", "search", "deal", "deal"]
