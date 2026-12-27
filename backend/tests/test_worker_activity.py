"""Señal de vida del worker: la escribe él y la API solo la lee."""

import json
from datetime import datetime, timedelta, timezone

import pytest
import redis
from app.main import app
from app.services import worker_activity
from fastapi.testclient import TestClient

client = TestClient(app)


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.writes = 0

    def set(self, key, value, ex=None):
        self.data[key] = value
        self.writes += 1

    def mget(self, keys):
        return [self.data.get(key) for key in keys]


@pytest.fixture()
def fake(monkeypatch) -> FakeRedis:
    server = FakeRedis()
    monkeypatch.setattr(worker_activity, "_client", lambda: server)
    monkeypatch.setattr(worker_activity, "_last_note", None)
    return server


def test_silent_worker_is_offline(fake) -> None:
    body = client.get("/internal/worker-status").json()
    assert body["online"] is False
    assert body["sources"] == {"autoscout24": None, "coches_net": None}


def test_activity_is_noted_once_every_few_minutes(fake) -> None:
    for _ in range(50):
        worker_activity.note_activity("images.analyze")
    assert fake.writes == 1
    body = client.get("/internal/worker-status").json()
    assert (body["online"], body["last_task"]) == (True, "images.analyze")


@pytest.mark.parametrize(("hours", "online"), [(5, True), (7, False)])
def test_offline_after_missing_a_round(fake, hours, online) -> None:
    at = datetime.now(timezone.utc) - timedelta(hours=hours)
    fake.data["worker:last_activity"] = json.dumps({"at": at.isoformat(), "task": "x"})
    assert client.get("/internal/worker-status").json()["online"] is online


def test_failed_search_is_published(fake, monkeypatch) -> None:
    from workers import tasks

    class Blocked:
        def run(self, **_):
            raise RuntimeError("https://portal.example/?clave=secreta")

    monkeypatch.setattr(tasks, "_acquire_lock", lambda _source: True)
    monkeypatch.setattr(tasks, "_release_lock", lambda _source: None)
    with pytest.raises(RuntimeError):
        tasks._run_scrape(
            "coches_net", Blocked(), max_pages=1, save_raw_response=False, enqueue_image_downloads=False
        )
    run = client.get("/internal/worker-status").json()["sources"]["coches_net"]
    assert run["error"] == "RuntimeError"
    assert "secreta" not in json.dumps(run)


def test_status_says_when_redis_is_down(monkeypatch) -> None:
    def down():
        raise redis.ConnectionError

    monkeypatch.setattr(worker_activity, "_client", down)
    assert client.get("/internal/worker-status").status_code == 503
    worker_activity.publish_last_run({}, "coches_net")  # no interrumpe la búsqueda
