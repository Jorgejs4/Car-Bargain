import json
from collections import Counter
from pathlib import Path

import httpx
import pytest
from app.models import Listing, ListingSnapshot
from app.services.raw_store import save_raw
from scrapers.autoscout24.scraper import AutoScout24Scraper
from scrapers.mobile_de.scraper import MobileDeScraper
from sqlalchemy import select
from sqlalchemy.orm import Session

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "mobile_de" / "search_page.html"


def _patch_lock(monkeypatch) -> None:
    from workers import tasks

    monkeypatch.setattr(tasks, "_acquire_lock", lambda source: True)


def test_scrape_mobile_de_task_ingests(monkeypatch) -> None:
    from workers import tasks

    _patch_lock(monkeypatch)

    fixture = FIXTURE.read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=fixture)

    scraper = MobileDeScraper(client=httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(tasks, "MobileDeScraper", lambda **kwargs: scraper)
    monkeypatch.setattr(tasks, "save_raw", lambda *a, **k: None)

    result = tasks.scrape_mobile_de(max_pages=1, enqueue_image_downloads=False)

    assert result["source"] == "mobile_de"
    assert result["listings"] == 24
    assert result["listings_created"] == 24
    assert result["snapshots_appended"] == 24
    assert result["events_emitted"] == 24

    from app.db.session import engine

    with Session(engine) as db:
        assert db.scalar(select(Listing).where(Listing.source == "mobile_de")) is not None
        assert db.scalar(select(ListingSnapshot)) is not None


def test_task_saves_raw_local(monkeypatch, tmp_path) -> None:
    from workers import tasks

    _patch_lock(monkeypatch)

    fixture = FIXTURE.read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=fixture)

    scraper = MobileDeScraper(client=httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(tasks, "MobileDeScraper", lambda **kwargs: scraper)
    monkeypatch.setattr("app.services.raw_store._DEFAULT_ROOT", tmp_path)

    saved: list[str] = []

    def fake_save_raw(content, source, name):
        location = save_raw(content, source, name)
        saved.append(location)
        return location

    monkeypatch.setattr(tasks, "save_raw", fake_save_raw)

    tasks.scrape_mobile_de(max_pages=1, enqueue_image_downloads=False)

    assert len(saved) == 1
    assert saved[0] and "srp_page_1.html" in saved[0]
    assert list(tmp_path.rglob("*.html"))


def test_ingest_runs_twice_is_idempotent_for_listing_count(monkeypatch) -> None:
    from workers import tasks

    _patch_lock(monkeypatch)

    fixture = FIXTURE.read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=fixture)

    scraper = MobileDeScraper(client=httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(tasks, "MobileDeScraper", lambda **kwargs: scraper)
    monkeypatch.setattr(tasks, "save_raw", lambda *a, **k: None)

    tasks.scrape_mobile_de(max_pages=1, enqueue_image_downloads=False)
    second = tasks.scrape_mobile_de(max_pages=1, enqueue_image_downloads=False)

    assert second["listings_created"] == 0
    # Sin cambios de precio, km o texto no se repite el snapshot.
    assert second["snapshots_appended"] == 0

    from app.db.session import engine

    with Session(engine) as db:
        listings = db.scalars(select(Listing).where(Listing.source == "mobile_de")).all()
        assert len(listings) == 24


def test_scrape_task_skips_when_lock_held(monkeypatch) -> None:
    from workers import tasks

    monkeypatch.setattr(tasks, "_acquire_lock", lambda source: False)

    result = tasks.scrape_mobile_de(max_pages=1)

    assert result["skipped"] is True
    assert result["reason"] == "lock"


def _srp_html(page_props: dict) -> str:
    wrapped = {"props": {"pageProps": page_props}}
    return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(wrapped)}</script>'


def test_scrape_autoscout24_task_ingests(monkeypatch) -> None:
    from workers import tasks

    _patch_lock(monkeypatch)

    state = json.loads(Path(__file__).resolve().parents[1].joinpath(
        "fixtures", "autoscout24", "srp.json"
    ).read_text(encoding="utf-8"))
    html = _srp_html(state["props"]["pageProps"])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html)

    scraper = AutoScout24Scraper(
        client=httpx.Client(transport=httpx.MockTransport(handler)), country_delay=0
    )
    monkeypatch.setattr(tasks, "followed_models", lambda db: ["bmw/320"])
    monkeypatch.setattr(tasks, "_searched_at", lambda key: {})
    monkeypatch.setattr(tasks, "_note_search", lambda key, names: None)
    monkeypatch.setattr(tasks, "AutoScout24Scraper", lambda **kwargs: scraper)
    monkeypatch.setattr(tasks, "save_raw", lambda *a, **k: None)

    result = tasks.scrape_autoscout24(max_pages=1, enqueue_image_downloads=False)

    assert result["source"] == "autoscout24"
    assert result["listings"] == 16  # 8 países EU × 2 listings del fixture
    assert result["listings_created"] == 2

    from app.db.session import engine

    with Session(engine) as db:
        assert db.scalar(select(Listing).where(Listing.source == "autoscout24")) is not None


def test_scrape_autoscout24_task_lock_per_source(monkeypatch) -> None:
    from workers import tasks

    monkeypatch.setattr(tasks, "_acquire_lock", lambda source: False)
    result = tasks.scrape_autoscout24(max_pages=1)
    assert result["skipped"] is True


def test_scrape_coches_net_task_ingests(monkeypatch) -> None:
    from workers import tasks

    _patch_lock(monkeypatch)

    state = json.loads(Path(__file__).resolve().parents[1].joinpath(
        "fixtures", "coches_net", "srp.json"
    ).read_text(encoding="utf-8"))

    # Se siguen el DS 7 y el León: el DS 4 y el Ibiza del portal no interesan.
    monkeypatch.setattr(tasks, "followed_models", lambda db: ["seat/leon", "ds/ds-7-crossback"])
    ads = Counter({("ds/ds7", "DS 7 Crossback"): 3, ("ds/ds4", "DS 4"): 9})
    asked: list[str] = []
    noted: list[str] = []
    monkeypatch.setattr(tasks, "_searched_at", lambda key: {})
    monkeypatch.setattr(tasks, "_note_search", lambda key, names: noted.extend(names))

    class FakeCochesNetScraper:
        def run(self, brand, choose_family, max_pages=1, on_page=None):
            asked.append(brand)
            assert choose_family(ads) == "ds/ds7"
            from scrapers.coches_net.mapper import CochesNetMapper
            from scrapers.coches_net.parser import CochesNetParser

            parser = CochesNetParser()
            mapper = CochesNetMapper()
            result = []
            for record in parser.parse(state):
                result.append(mapper.map(record))
            return result

    monkeypatch.setattr(tasks, "CochesNetScraper", lambda **kwargs: FakeCochesNetScraper())
    monkeypatch.setattr(tasks, "save_raw", lambda *a, **k: None)

    result = tasks.scrape_coches_net(max_pages=1, enqueue_image_downloads=False)

    assert result["source"] == "coches_net"
    assert result["listings_created"] == 1
    assert (asked, noted) == (["ds"], ["ds", "ds/ds7"])


def _make_committed_listing(raw_data: dict) -> int:
    """Inserta un listing+snapshot con una sesión real commiteada (visible para la task)."""
    from datetime import datetime, timezone

    from app.db.session import engine
    from app.models import Listing, ListingSnapshot, ListingStatus

    with Session(engine) as db:
        listing = Listing(
            source="mobile_de",
            source_listing_id="IMG-001",
            first_seen_at=datetime.now(timezone.utc),
            status=ListingStatus.ACTIVE,
        )
        db.add(listing)
        db.flush()
        db.add(
            ListingSnapshot(
                listing_id=listing.id,
                scraped_at=datetime.now(timezone.utc),
                price=10000.0,
                raw_data=raw_data,
            )
        )
        db.commit()
        return listing.id


def test_download_listing_images_task(monkeypatch, tmp_path) -> None:
    from workers import tasks

    listing_id = _make_committed_listing(
        {
            "image_urls": [
                "https://pictures.mobile.de/1?a=1",
                "https://pictures.mobile.de/2.png",
            ]
        }
    )
    monkeypatch.setattr("app.services.raw_store._DEFAULT_ROOT", tmp_path)
    monkeypatch.setattr(tasks, "_enqueue_analyze", lambda *a, **k: None)

    def handler(request: httpx.Request) -> httpx.Response:
        content_type = "image/png" if request.url.path.endswith(".png") else "image/jpeg"
        return httpx.Response(200, content=b"\x00\x01fake-image", headers={"content-type": content_type})

    monkeypatch.setattr(
        "app.services.listing_images._image_client",
        lambda: httpx.Client(transport=httpx.MockTransport(handler)),
    )

    result = tasks.download_listing_images(listing_id)

    assert result["status"] == "done"
    assert result["downloaded"] == 2
    assert result["failed"] == 0

    image_dir = tmp_path / "mobile_de" / "images" / "IMG-001"
    assert (image_dir / "01.jpg").read_bytes() == b"\x00\x01fake-image"
    assert (image_dir / "02.png").read_bytes() == b"\x00\x01fake-image"
    manifest = image_dir / "manifest.json"
    assert manifest.exists()
    assert len(__import__("json").loads(manifest.read_text(encoding="utf-8"))["images"]) == 2


def test_download_listing_images_enqueues_analyze(monkeypatch, tmp_path) -> None:
    from workers import tasks

    listing_id = _make_committed_listing({"image_urls": ["https://pictures.mobile.de/1"]})
    monkeypatch.setattr("app.services.raw_store._DEFAULT_ROOT", tmp_path)
    enqueued: list[int] = []
    monkeypatch.setattr(tasks, "_enqueue_analyze", lambda lid: enqueued.append(lid))

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x", headers={"content-type": "image/jpeg"})

    monkeypatch.setattr(
        "app.services.listing_images._image_client",
        lambda: httpx.Client(transport=httpx.MockTransport(handler)),
    )

    tasks.download_listing_images(listing_id)

    assert enqueued == [listing_id]


def test_download_listing_images_reports_failures(monkeypatch, tmp_path) -> None:
    from workers import tasks

    listing_id = _make_committed_listing(
        {"image_urls": ["https://pictures.mobile.de/1", "https://pictures.mobile.de/2"]}
    )
    monkeypatch.setattr("app.services.raw_store._DEFAULT_ROOT", tmp_path)
    monkeypatch.setattr(tasks, "_enqueue_analyze", lambda *a, **k: None)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403 if request.url.path.endswith("/2") else 200, content=b"data")

    monkeypatch.setattr(
        "app.services.listing_images._image_client",
        lambda: httpx.Client(transport=httpx.MockTransport(handler)),
    )

    result = tasks.download_listing_images(listing_id)

    assert result["downloaded"] == 1
    assert result["failed"] == 1


def test_update_listing_status_task() -> None:
    from datetime import datetime, timedelta, timezone

    from app.db.session import engine
    from app.models import ListingStatus
    from workers import tasks

    listing_id = _make_committed_listing({})
    with Session(engine) as db:
        listing = db.get(Listing, listing_id)
        listing.status = ListingStatus.ACTIVE
        listing.last_seen_at = datetime.now(timezone.utc) - timedelta(days=30)
        db.commit()

    assert tasks.update_listing_status() == {"stale": 1}
    with Session(engine) as db:
        assert db.get(Listing, listing_id).status == ListingStatus.STALE


def test_scheduled_tasks_exist_and_expire_before_the_next_round() -> None:
    from workers import tasks  # noqa: F401
    from workers.celery_app import celery_app

    for entry in celery_app.conf.beat_schedule.values():
        assert entry["task"] in celery_app.tasks
        assert entry["options"]["expires"] < 6 * 3600


def test_update_listing_statuses_requires_complete_scan() -> None:
    from datetime import datetime, timezone

    from app.db.session import engine
    from app.models import Listing, ListingStatus
    from app.services.status import update_listing_statuses

    now = datetime.now(timezone.utc)
    with Session(engine) as db:
        for sid in ("stale", "removed", "fresh"):
            db.add(
                Listing(
                    source="mobile_de",
                    source_listing_id=sid,
                    first_seen_at=now,
                    status=ListingStatus.ACTIVE,
                )
            )
        db.commit()

    with Session(engine) as db:
        result = update_listing_statuses(
            db,
            source="mobile_de",
            seen_source_listing_ids={"fresh"},
            run_complete=True,
        )
        db.commit()

    assert result.checked == 3
    assert result.stale == 0
    assert result.removed == 0


class _FakeAnalyzer:
    model_version = "fake/1.0"

    def __init__(self, results: list[tuple[str, float]]) -> None:
        self._results = results
        self._index = 0

    def classify_scene(self, image_path: str):
        return "exterior", 1.0

    def encode(self, image_path: str):
        import numpy as np

        return np.zeros(512, dtype=np.float32)

    def classify(self, image_path: str):
        from app.schemas.photo_analysis import PhotoAnalysisResult

        label, probability = self._results[self._index % len(self._results)]
        self._index += 1
        return PhotoAnalysisResult(label=label, probability=probability, model_version=self.model_version)


def _make_committed_listing_with_images(tmp_path, urls: list[str]) -> int:
    """Crea listing + snapshot con imágenes locales + manifest en tmp_path."""
    import json as _json

    listing_id = _make_committed_listing({"image_urls": urls})
    image_dir = tmp_path / "mobile_de" / "images" / "IMG-001"
    image_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {}
    for index, url in enumerate(urls, start=1):
        image_file = image_dir / f"{index:02d}.jpg"
        image_file.write_bytes(b"fake-image-bytes")
        paths[url] = str(image_file)
    (image_dir / "manifest.json").write_text(
        _json.dumps(
            {
                "images": [
                    {"source_url": url, "local_path": path, "status": "ok"} for url, path in paths.items()
                ]
            }
        ),
        encoding="utf-8",
    )
    return listing_id


def test_analyze_listing_images_task(monkeypatch, tmp_path) -> None:
    from workers import tasks

    urls = ["https://pictures.mobile.de/1", "https://pictures.mobile.de/2"]
    listing_id = _make_committed_listing_with_images(tmp_path, urls)
    monkeypatch.setattr("app.services.raw_store._DEFAULT_ROOT", tmp_path)
    monkeypatch.setattr(
        tasks,
        "get_vision_analyzer",
        lambda: _FakeAnalyzer([("abolladura", 0.8), ("roces", 0.85)]),
    )

    result = tasks.analyze_listing_images(listing_id)

    assert result["status"] == "done"
    assert result["analyzed"] == 2
    assert result["failed"] == 0
    assert result["has_visible_damage"] is True
    assert result["needs_review"] is False

    from app.db.session import engine
    from app.models import Listing, PhotoAnalysis

    with Session(engine) as db:
        analyses = db.scalars(select(PhotoAnalysis).where(PhotoAnalysis.listing_id == listing_id)).all()
        assert len(analyses) == 2
        labels = {a.label for a in analyses}
        assert labels == {"abolladura", "roces"}

        listing = db.get(Listing, listing_id)
        assert listing.photo_signals["has_visible_damage"] is True
        assert set(listing.photo_signals["damage_types"]) == {"abolladura", "roces"}
        assert listing.photo_signals["photo_damage_prob"] == 0.85
        assert listing.needs_review is False
        assert listing.risk_score is not None


def test_only_photos_with_a_warning_are_kept(monkeypatch, tmp_path) -> None:
    from app.db.session import engine
    from app.models import Listing, PhotoAnalysis
    from workers import tasks

    urls = [f"https://pictures.mobile.de/{i}" for i in range(3)]
    listing_id = _make_committed_listing_with_images(tmp_path, urls)
    monkeypatch.setattr("app.services.raw_store._DEFAULT_ROOT", tmp_path)
    monkeypatch.setattr(tasks.settings, "cv_keep_photos", True)

    def analyze(*results) -> tuple[list[str], int]:
        monkeypatch.setattr(tasks, "get_vision_analyzer", lambda: _FakeAnalyzer(list(results)))
        tasks.analyze_listing_images(listing_id)
        with Session(engine) as db:
            rows = select(PhotoAnalysis.image_url).where(PhotoAnalysis.listing_id == listing_id)
            return list(db.scalars(rows)), db.get(Listing, listing_id).photo_signals["analyzed_images"]

    clean = ("sin daños", 0.9)
    assert analyze(clean, ("roces", 0.8), clean) == ([urls[1]], 3)
    # Otro análisis sustituye al anterior: el detector nuevo ya no ve daño en esa foto.
    assert analyze(clean, clean, clean) == ([], 3)


def test_analyze_listing_images_text_photo_contradiction(monkeypatch, tmp_path) -> None:
    from datetime import datetime, timezone

    from app.db.session import engine
    from app.models import Listing, ListingSnapshot
    from workers import tasks

    listing_id = _make_committed_listing_with_images(
        tmp_path, ["https://pictures.mobile.de/1", "https://pictures.mobile.de/2"]
    )
    monkeypatch.setattr("app.services.raw_store._DEFAULT_ROOT", tmp_path)
    with Session(engine) as db:
        listing = db.get(Listing, listing_id)
        listing.photo_signals = None
        listing.needs_review = False
        listing.risk_score = None
        db.add(
            ListingSnapshot(
                listing_id=listing_id,
                scraped_at=datetime.now(timezone.utc),
                price=10000.0,
                condition_signals={
                    "accident_free": True,
                    "has_accident": False,
                    "has_cosmetic_damage": False,
                    "has_rust": False,
                    "has_engine_issue": False,
                    "text_contradiction": False,
                },
                raw_data={"image_urls": ["https://pictures.mobile.de/1", "https://pictures.mobile.de/2"]},
            )
        )
        db.commit()

    monkeypatch.setattr(
        tasks, "get_vision_analyzer", lambda: _FakeAnalyzer([("óxido", 0.9), ("roces", 0.8)])
    )

    result = tasks.analyze_listing_images(listing_id)

    assert result["needs_review"] is True
    assert result["risk_score"] == 1.0

    with Session(engine) as db:
        listing = db.get(Listing, listing_id)
        assert listing.needs_review is True
        assert listing.photo_signals["has_visible_damage"] is True


def test_listing_without_photos_is_not_asked_again(monkeypatch, tmp_path) -> None:
    from app.db.session import engine
    from app.models import Listing
    from app.services.photo_value import PHOTO_VALUE_VERSION
    from workers import tasks

    listing_id = _make_committed_listing({"image_urls": ["https://pictures.mobile.de/1"]})
    known = {"has_visible_damage": True, "damage_types": ["roces"]}
    with Session(engine) as db:
        db.get(Listing, listing_id).photo_signals = known
        db.commit()
    monkeypatch.setattr("app.services.raw_store._DEFAULT_ROOT", tmp_path)
    monkeypatch.setattr(tasks, "get_vision_analyzer", lambda: _FakeAnalyzer([("sin daños", 0.9)]))

    def _answer(status: int) -> None:
        transport = httpx.MockTransport(lambda request: httpx.Response(status))
        monkeypatch.setattr(
            "app.services.listing_images._image_client", lambda: httpx.Client(transport=transport)
        )

    _answer(404)
    assert tasks.analyze_listing_images(listing_id)["status"] == "no_images"
    with Session(engine) as db:
        signals = db.get(Listing, listing_id).photo_signals
    assert signals == known | {"value_version": PHOTO_VALUE_VERSION}


def test_analyze_listing_images_cv_unavailable(monkeypatch, tmp_path) -> None:
    from workers import tasks

    listing_id = _make_committed_listing({"image_urls": ["https://pictures.mobile.de/1"]})
    monkeypatch.setattr("app.services.raw_store._DEFAULT_ROOT", tmp_path)
    monkeypatch.setattr(
        tasks,
        "get_vision_analyzer",
        lambda: (_ for _ in ()).throw(tasks.VisionUnavailableError("no torch")),
    )

    result = tasks.analyze_listing_images(listing_id)

    assert result["status"] == "cv_unavailable"


def test_analyze_pending_listings_enqueues_only_unanalyzed(monkeypatch, tmp_path) -> None:
    from datetime import datetime, timezone

    from app.db.session import engine
    from app.models import Listing, ListingStatus
    from app.services.photo_value import PHOTO_VALUE_VERSION
    from app.services.vision import MODEL_VERSION
    from workers import tasks

    def _listing(sid: str) -> int:
        with Session(engine) as db:
            listing = Listing(
                source="mobile_de",
                source_listing_id=sid,
                first_seen_at=datetime.now(timezone.utc),
                status=ListingStatus.ACTIVE,
            )
            db.add(listing)
            db.flush()
            db.add(
                ListingSnapshot(
                    listing_id=listing.id,
                    scraped_at=datetime.now(timezone.utc),
                    price=10000.0,
                    raw_data={"image_urls": ["https://pictures.mobile.de/1"]},
                )
            )
            db.commit()
            return listing.id

    archived_id = _listing("P-0")
    id_a = _listing("P-1")
    id_b = _listing("P-2")
    analyzed_id = _listing("P-3")
    repeated_id = _listing("P-4")
    outdated_id = _listing("P-5")

    with Session(engine) as db:
        done = {"value_version": PHOTO_VALUE_VERSION, "model_version": MODEL_VERSION}
        db.get(Listing, analyzed_id).photo_signals = done
        # Con nota, pero mirado por un detector de daños anterior: detrás de los que no la tienen.
        db.get(Listing, outdated_id).photo_signals = done | {"model_version": "anterior"}
        # Puntuado con una versión anterior: hay que repetirlo.
        db.get(Listing, id_b).photo_signals = {"value_version": "photo-value-v0", "value": 0.1}
        db.get(Listing, archived_id).status = ListingStatus.REMOVED
        db.get(Listing, repeated_id).duplicate_of_id = id_a
        db.commit()

    monkeypatch.setattr(tasks, "get_vision_analyzer", lambda: object())
    enqueued: list[int] = []
    monkeypatch.setattr(
        tasks.analyze_listing_images, "apply_async", lambda args, **_: enqueued.append(args[0])
    )

    result = tasks.analyze_pending_listings(limit=50)

    assert result["enqueued"] == 4
    assert enqueued == [id_b, id_a, outdated_id, archived_id]  # el histórico, al final
    assert analyzed_id not in enqueued


def test_enrich_reads_seller_text_and_co2(monkeypatch) -> None:
    from app.db.session import engine
    from app.models import Listing, Vehicle
    from workers import tasks

    listing_id = _make_committed_listing({})
    with Session(engine) as db:
        vehicle = Vehicle(brand="Volkswagen", model="Golf", year=2015)
        db.add(vehicle)
        db.flush()
        listing = db.get(Listing, listing_id)
        listing.url, listing.vehicle_id = "https://example.test/1", vehicle.id
        db.commit()
        assert tasks.pending_text_ids(db, 10) == ([], [listing_id])

    monkeypatch.setattr(
        tasks,
        "fetch_listing_detail",
        lambda source, url: {"description": "Motorschaden, nicht fahrbereit.", "co2_g_km": 139.0, "specs": {"body": 1}},
    )
    assert tasks.enrich_listing_text(listing_id)["deal_eligible"] is False
    co2_of_the_ad = (
        select(ListingSnapshot.raw_data["co2_g_km"].astext)
        .where(ListingSnapshot.listing_id == listing_id)
        .order_by(ListingSnapshot.id.desc())
        .limit(1)
    )

    with Session(engine) as db:
        listing = db.get(Listing, listing_id)
        assert listing.text_signals["has_problem"] is True
        assert float(listing.vehicle.co2_g_km) == 139.0
        assert db.scalar(co2_of_the_ad) == "139.0"
        latest = select(ListingSnapshot).where(ListingSnapshot.listing_id == listing_id)
        assert db.scalars(latest.order_by(ListingSnapshot.id.desc())).first().raw_data["specs"] == {"body": 1}
        # Ya leído con esta versión: no se vuelve a pedir.
        assert tasks.pending_text_ids(db, 10) == ([], [])


def test_enrich_keeps_the_ad_pending_when_the_site_blocks(monkeypatch) -> None:
    from app.db.session import engine
    from app.models import Listing
    from app.services.detail_text import DetailBlockedError
    from workers import tasks

    listing_id = _make_committed_listing({})
    with Session(engine) as db:
        db.get(Listing, listing_id).url = "https://example.test/1"
        db.commit()

    asked = []

    def _blocked(source, url):
        asked.append(url)
        raise DetailBlockedError(source)

    monkeypatch.setattr(tasks, "_blocked_until", {})
    monkeypatch.setattr(tasks, "fetch_listing_detail", _blocked)
    assert tasks.enrich_listing_text(listing_id)["status"] == "blocked"
    # Mientras dura la pausa no se vuelve a pedir nada a ese portal.
    assert tasks.enrich_listing_text(listing_id)["status"] == "blocked"
    assert len(asked) == 1
    with Session(engine) as db:
        assert tasks.pending_text_ids(db, 10) == ([], [listing_id])


def test_photo_sample_covers_the_whole_gallery() -> None:
    from workers.tasks import _photo_sample

    urls = [str(i) for i in range(40)]
    sample = _photo_sample(urls)
    assert len(sample) == len(set(sample)) == 16
    assert int(sample[-1]) > 35
    assert _photo_sample(urls[:5]) == urls[:5]


@pytest.mark.parametrize("cv_enabled", [True, False])
def test_photos_are_only_downloaded_when_cv_is_enabled(monkeypatch, cv_enabled: bool) -> None:
    from types import SimpleNamespace

    from app.services.ingest import IngestResult
    from workers import tasks

    _patch_lock(monkeypatch)
    photos: list[int] = []
    texts: list[int] = []
    monkeypatch.setattr(tasks.settings, "cv_enabled", cv_enabled)
    monkeypatch.setattr(tasks, "SessionLocal", lambda: SimpleNamespace(commit=lambda: None, close=lambda: None))
    monkeypatch.setattr(tasks, "ingest_listings", lambda *_: IngestResult(changed_listing_ids=[7]))
    monkeypatch.setattr(tasks, "publish_last_run", lambda *_: None)
    monkeypatch.setattr(tasks.download_listing_images, "delay", photos.append)
    monkeypatch.setattr(tasks.enrich_listing_text, "delay", texts.append)

    tasks._run_scrape(
        "autoscout24",
        SimpleNamespace(run=lambda **_: []),
        max_pages=1,
        save_raw_response=False,
        enqueue_image_downloads=True,
    )

    assert photos == ([7] if cv_enabled else [])
    assert texts == [7]


def test_spain_is_searched_in_depth_without_repeating_cars(monkeypatch) -> None:
    from datetime import datetime, timezone

    from app.core.config import settings
    from scrapers.base.models import NormalizedListing
    from workers import tasks

    _patch_lock(monkeypatch)
    calls: list[dict] = []

    def ad(source_id: str, mileage: int | None = 50_000) -> NormalizedListing:
        return NormalizedListing(
            source="autoscout24", source_listing_id=source_id, url=f"https://x/{source_id}",
            title="Audi A3", brand="Audi", model="A3", year=2020, mileage=mileage,
            price=15_000, country="ES",
            scraped_at=datetime.now(timezone.utc),
        )

    class FakeScraper:
        def run(self, **kwargs):
            calls.append(kwargs)
            # Las cadenas repiten el mismo coche en cada ciudad.
            return [ad("sevilla"), ad("madrid"), ad("otro", 60_000), ad("s1", None), ad("s2", None)]

    monkeypatch.setattr(tasks, "AutoScout24Scraper", FakeScraper)
    monkeypatch.setattr(tasks, "followed_models", lambda db: [f"m/{i}" for i in range(20)])
    monkeypatch.setattr(tasks, "_searched_at", lambda key: {})
    monkeypatch.setattr(tasks, "_note_search", lambda key, names: None)

    result = tasks.scrape_autoscout24_spain()

    assert result["listings_created"] == 4
    assert calls[0]["country_codes"] == ["E"]
    assert calls[0]["max_pages"] == settings.scraper_spain_pages


def test_spain_starts_with_the_models_not_searched_for_longest(monkeypatch) -> None:
    from workers import tasks

    class FakeRedis:
        saved = {}  # noqa: RUF012

        def hgetall(self, key):
            return self.saved

        def hset(self, key, mapping):
            self.saved |= {k.encode(): str(v).encode() for k, v in mapping.items()}

    monkeypatch.setattr(tasks, "_redis", FakeRedis)
    models = [f"m/{i}" for i in range(4)]
    # De "m/3" y "m/2" hay menos coches en España: van antes.
    cars = {f"m/{i}": 40 - i for i in range(4)}

    seen = []
    for now in (100.0, 200.0, 300.0):
        monkeypatch.setattr(tasks.time, "time", lambda now=now: now)
        turn = tasks.longest_unsearched(models, "turnos", first=cars.get)[:2]
        tasks._note_search("turnos", turn)
        seen.append(turn)
    assert seen == [["m/3", "m/2"], ["m/1", "m/0"], ["m/3", "m/2"]]
    # Uno recién descubierto va el primero.
    assert tasks.longest_unsearched([*models, "m/9"], "turnos", first=lambda _: 0)[:2] == ["m/9", "m/0"]


@pytest.mark.parametrize("keep", [True, False])
def test_photos_are_deleted_after_the_analysis_unless_kept(monkeypatch, tmp_path, keep: bool) -> None:
    from workers import tasks

    listing_id = _make_committed_listing_with_images(tmp_path, ["https://pictures.mobile.de/1"])
    monkeypatch.setattr("app.services.raw_store._DEFAULT_ROOT", tmp_path)
    monkeypatch.setattr(tasks.settings, "cv_keep_photos", keep)
    monkeypatch.setattr(tasks, "get_vision_analyzer", lambda: _FakeAnalyzer([("sin daños", 0.9)]))

    assert tasks.analyze_listing_images(listing_id)["analyzed"] == 1
    assert (tmp_path / "mobile_de" / "images" / "IMG-001").exists() is keep


def test_photo_tasks_wait_for_the_rest() -> None:
    from workers import tasks

    assert tasks.download_listing_images.priority == tasks.analyze_listing_images.priority == 9


def test_the_photo_model_leaves_memory_for_other_tasks(monkeypatch) -> None:
    from workers import tasks

    released: list[bool] = []
    monkeypatch.setattr(tasks, "release_vision_analyzer", lambda: released.append(True))

    tasks._free_photo_model(task=tasks.analyze_listing_images)
    assert released == []
    tasks._free_photo_model(task=tasks.scrape_autoscout24)
    assert released == [True]


def test_every_task_returns_its_memory(monkeypatch) -> None:
    from celery.signals import task_postrun
    from workers import tasks

    returned: list[bool] = []
    monkeypatch.setattr(tasks, "return_free_memory", lambda: returned.append(True))

    task_postrun.send(sender=tasks.score_bargains, task=tasks.score_bargains)

    assert returned == [True]


def test_return_free_memory_works_on_this_system() -> None:
    from workers.memory import return_free_memory

    return_free_memory()


def test_sparse_years_put_first_those_advertised_abroad(monkeypatch) -> None:
    from datetime import datetime, timezone

    from app.db.session import SessionLocal
    from app.services.ingest import ingest_listings
    from scrapers.base.models import NormalizedListing
    from workers import tasks

    ads = [(2020, "ES", 3), (2012, "ES", 1), (2016, "DE", 2), (2012, "DE", 1)]
    listings = [
        NormalizedListing(
            source="autoscout24", source_listing_id=f"{year}{country}{i}", url="https://x/1",
            title="Mercedes A 180", brand="Mercedes-Benz", model="A 180", year=year,
            mileage=50_000 + 777 * i, price=15_000, country=country,
            scraped_at=datetime.now(timezone.utc),
        )
        for year, country, n in ads
        for i in range(n)
    ]
    monkeypatch.setattr(tasks.settings, "scraper_spain_min_per_year", 3)
    with SessionLocal() as db:
        ingest_listings(db, listings)
        years = tasks.sparse_years(tasks.cars_by_year(db), ["mercedes-benz/a-180", "audi/a3"])
        db.rollback()

    assert years == {"mercedes-benz/a-180": [2016, 2012], "audi/a3": []}


def test_ads_read_before_the_specs_existed_are_read_again_after_the_rest(db_session) -> None:
    from scrapers.base.condition import ANALYZER_VERSION
    from workers import tasks

    from tests import helpers

    read = {"detail_fetched": True, "analyzer_version": ANALYZER_VERSION}
    vehicle = helpers.make_vehicle(db_session)
    ads = [
        helpers.make_listing(db_session, vehicle=vehicle, source=source, text_signals=signals)
        for source, signals in (
            ("autoscout24", read),
            ("autoscout24", read | {"specs_read": True}),
            ("autoscout24", {}),
            ("mobile_de", read),
        )
    ]
    ads[0].absolute_margin = 5_000  # ni con más margen se adelanta a uno sin leer
    db_session.flush()
    old, _, unread, _ = (ad.id for ad in ads)
    assert tasks.pending_text_ids(db_session, 10)[1] == [unread, old]
