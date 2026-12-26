"""Tests de la API REST de listings (Fase 4)."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.main import app
from app.models import ListingEvent, ListingEventType, ListingSnapshot, ListingStatus
from fastapi.testclient import TestClient

from tests import helpers

client = TestClient(app)


def _seed_one(db, **kwargs):
    vehicle = helpers.make_vehicle(db, **kwargs.pop("vehicle_kwargs", {}))
    listing = helpers.make_listing(db, vehicle=vehicle, **kwargs.pop("listing_kwargs", {}))
    helpers.make_snapshot(db, listing, **kwargs.pop("snapshot_kwargs", {}))
    db.commit()
    return vehicle, listing


def test_listings_defaults_to_active_and_exposes_signals(committed_session) -> None:
    _, l = _seed_one(
        committed_session,
        snapshot_kwargs={
            "price": 15900,
            "mileage": 80000,
            "title": "BMW 320d",
            "condition_signals": {"accident_free": True},
        },
        listing_kwargs={
            "needs_review": True,
            "photo_signals": {"has_visible_damage": True, "damage_types": ["abolladura"]},
            "risk_score": Decimal("0.55"),
        },
    )
    _seed_one(
        committed_session,
        listing_kwargs={"source_listing_id": "L2", "status": ListingStatus.REMOVED},
        vehicle_kwargs={"brand": "Audi", "model": "A4", "year": 2021, "fuel": "petrol"},
        snapshot_kwargs={"price": 30000},
    )

    response = client.get("/api/v1/listings")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["id"] == l.id
    assert item["brand"] == "BMW"
    assert item["model"] == "320d"
    assert item["year"] == 2019
    assert item["price"] == 15900.0
    assert item["mileage"] == 80000
    assert item["title"] == "BMW 320d"
    assert item["status"] == "ACTIVE"
    assert item["condition_signals"] == {"accident_free": True}
    assert item["photo_signals"]["has_visible_damage"] is True
    assert item["needs_review"] is True
    assert item["risk_score"] == 0.55


def test_listings_active_endpoint_only_active(committed_session) -> None:
    _seed_one(committed_session, listing_kwargs={"source_listing_id": "L1", "status": ListingStatus.ACTIVE})
    _seed_one(
        committed_session,
        listing_kwargs={"source_listing_id": "L2", "status": ListingStatus.STALE},
        vehicle_kwargs={"brand": "Audi", "model": "A4"},
    )
    response = client.get("/api/v1/listings/active")
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["source_listing_id"] == "L1"


def test_listings_filters(committed_session) -> None:
    _seed_one(
        committed_session,
        listing_kwargs={"source_listing_id": "L1"},
        snapshot_kwargs={"price": 15900, "mileage": 80000},
    )
    _seed_one(
        committed_session,
        vehicle_kwargs={"brand": "Audi", "model": "A4", "year": 2021, "fuel": "petrol", "transmission": "manual"},
        listing_kwargs={"source_listing_id": "L2", "country": "FR"},
        snapshot_kwargs={"price": 30000, "mileage": 20000},
    )

    cases = [
        {"brand": "BMW"},
        {"price_max": 20000},
        {"price_min": 20000},
        {"mileage_max": 50000},
        {"year_min": 2020},
        {"fuel": "petrol"},
        {"transmission": "automatic"},
        {"country": "DE"},
    ]
    for params in cases:
        assert client.get("/api/v1/listings", params=params).json()["total"] == 1, params

    assert client.get("/api/v1/listings", params={"brand": "Nada"}).json()["total"] == 0
    assert client.get("/api/v1/listings", params={"model": "4"}).json()["total"] == 1


def test_only_clean_excludes_problems_unknown_and_unvalued(committed_session) -> None:
    clean = {"deal_eligible": True, "has_problem": False}
    problem = {"deal_eligible": False, "has_problem": True}
    for source_id, signals, margin in (
        ("clean", clean, 1500),
        ("unvalued", clean, None),
        ("problem", problem, 1500),
        ("unknown", None, 1500),
    ):
        _, listing = _seed_one(
            committed_session,
            listing_kwargs={"source_listing_id": source_id, "text_signals": signals},
        )
        listing.absolute_margin = margin
    committed_session.commit()

    response = client.get("/api/v1/listings", params={"only_clean": "true"})
    assert response.status_code == 200
    assert [item["source_listing_id"] for item in response.json()["items"]] == ["clean"]


def test_listings_pagination(committed_session) -> None:
    for i in range(25):
        _seed_one(
            committed_session,
            vehicle_kwargs={"brand": "BMW", "model": f"M{i}", "year": 2015 + i % 8},
            listing_kwargs={"source_listing_id": f"P{i}"},
            snapshot_kwargs={"price": 10000 + i},
        )

    page1 = client.get("/api/v1/listings", params={"page": 1, "page_size": 10}).json()
    assert page1["total"] == 25
    assert page1["pages"] == 3
    assert len(page1["items"]) == 10

    page2 = client.get("/api/v1/listings", params={"page": 2, "page_size": 10}).json()
    assert len(page2["items"]) == 10
    ids_1 = {i["id"] for i in page1["items"]}
    ids_2 = {i["id"] for i in page2["items"]}
    assert ids_1.isdisjoint(ids_2)


def test_listing_detail(committed_session) -> None:
    _, l = _seed_one(committed_session, snapshot_kwargs={"price": 15900, "mileage": 80000})

    now = datetime.now(timezone.utc)
    committed_session.add(
        ListingSnapshot(
            listing_id=l.id,
            scraped_at=now - timedelta(days=1),
            price=Decimal(17000),
            mileage=79000,
        )
    )
    committed_session.add(
        ListingEvent(
            listing_id=l.id,
            event_type=ListingEventType.PRICE_CHANGED,
            event_timestamp=now,
            old_value={"price": "17000"},
            new_value={"price": "15900"},
        )
    )
    committed_session.commit()

    response = client.get(f"/api/v1/listings/{l.id}")
    assert response.status_code == 200
    body = response.json()
    assert body["brand"] == "BMW"
    assert body["price"] == 15900.0
    assert body["current_snapshot"]["price"] == 15900.0
    assert body["current_snapshot"]["mileage"] == 80000
    assert body["vehicle"]["brand"] == "BMW"
    assert len(body["snapshots"]) == 2
    assert body["snapshots"][0]["price"] == 17000.0
    assert body["snapshots"][1]["price"] == 15900.0
    assert len(body["events"]) == 1
    assert body["events"][0]["event_type"] == "PRICE_CHANGED"
    assert body["photo_analyses"] == []


def test_listing_detail_404(committed_session) -> None:
    assert client.get("/api/v1/listings/999999").status_code == 404


def test_active_default_excludes_historical(committed_session) -> None:
    _seed_one(committed_session, listing_kwargs={"source_listing_id": "L1", "status": ListingStatus.ACTIVE})
    _seed_one(
        committed_session,
        vehicle_kwargs={"brand": "Audi", "model": "A4"},
        listing_kwargs={"source_listing_id": "L2", "status": ListingStatus.ACTIVE, "is_historical": True},
    )

    response = client.get("/api/v1/listings")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["source_listing_id"] == "L1"
    assert body["items"][0]["is_historical"] is False


def test_historical_endpoint_returns_everything(committed_session) -> None:
    _seed_one(committed_session, listing_kwargs={"source_listing_id": "L1", "status": ListingStatus.ACTIVE})
    _seed_one(
        committed_session,
        vehicle_kwargs={"brand": "Audi", "model": "A4"},
        listing_kwargs={"source_listing_id": "L2", "status": ListingStatus.REMOVED, "is_historical": True},
    )
    _seed_one(
        committed_session,
        vehicle_kwargs={"brand": "Seat", "model": "Ibiza"},
        listing_kwargs={"source_listing_id": "L3", "status": ListingStatus.SOLD},
    )

    response = client.get("/api/v1/listings/historical")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    statuses = {item["status"] for item in body["items"]}
    assert statuses == {"ACTIVE", "REMOVED", "SOLD"}
    assert any(item["is_historical"] for item in body["items"])


def test_is_historical_filter_explicit(committed_session) -> None:
    _seed_one(committed_session, listing_kwargs={"source_listing_id": "L1", "status": ListingStatus.ACTIVE})
    _seed_one(
        committed_session,
        vehicle_kwargs={"brand": "Audi", "model": "A4"},
        listing_kwargs={"source_listing_id": "L2", "status": ListingStatus.ACTIVE, "is_historical": True},
    )

    only_hist = client.get("/api/v1/listings", params={"is_historical": "true"}).json()
    assert only_hist["total"] == 1
    assert only_hist["items"][0]["is_historical"] is True

    only_live = client.get("/api/v1/listings", params={"is_historical": "false"}).json()
    assert only_live["total"] == 1
    assert only_live["items"][0]["is_historical"] is False


def test_changing_status_requires_internal_key(committed_session) -> None:
    _, listing = _seed_one(committed_session)
    url = f"/api/v1/listings/{listing.id}/status"

    assert client.patch(url, json={"status": "SOLD"}).status_code == 401
    wrong = {"X-Internal-Key": "otra"}
    assert client.patch(url, json={"status": "SOLD"}, headers=wrong).status_code == 401
    committed_session.refresh(listing)
    assert listing.status == ListingStatus.ACTIVE

    valid = {"X-Internal-Key": "dev-internal-key-change-me"}
    response = client.patch(url, json={"status": "SOLD"}, headers=valid)
    assert response.status_code == 200
    assert response.json()["status"] == "SOLD"


def test_brand_filter_ignores_case(committed_session) -> None:
    for i, brand in enumerate(["Audi", "AUDI", "BMW"]):
        _seed_one(
            committed_session,
            vehicle_kwargs={"brand": brand, "model": "A3"},
            listing_kwargs={"source_listing_id": f"C{i}"},
        )
    for brand in ("Audi", "AUDI", "audi"):
        body = client.get("/api/v1/listings", params={"brand": brand}).json()
        assert {item["source_listing_id"] for item in body["items"]} == {"C0", "C1"}


def test_margin_is_sale_in_spain_minus_purchase_and_import(committed_session) -> None:
    """Orden, filtro y tarjeta usan la misma cuenta, valga lo que valga en origen."""
    for source_id, country, price, sale, import_cost, discount in (
        ("aleman", "DE", 23290, 25531, 2156, 9536),
        ("frances", "FR", 17990, 27550, 3504, 9000),
        ("espanol", "ES", 8000, 10000, None, 2000),
        ("sin_venta_en_espana", "AT", 32800, None, 2000, 18000),
        # Valorado con otros países: no se sabe por cuánto se vendería aquí.
        ("espanol_sin_comparables", "ES", 10000, None, None, 5000),
    ):
        _, listing = _seed_one(
            committed_session,
            listing_kwargs={"source_listing_id": source_id, "country": country},
            snapshot_kwargs={"price": price},
        )
        listing.absolute_margin = discount
        listing.cross_border_margin = 2000 if source_id == "espanol" else None
        listing.predicted_price_es = sale
        if import_cost is not None:
            listing.total_cost_es = price + import_cost
            listing.cross_border_margin = sale - price - import_cost if sale else None
    committed_session.commit()

    def search(**params) -> list[dict]:
        return client.get("/api/v1/listings", params=params).json()["items"]

    ids = lambda items: [item["source_listing_id"] for item in items]
    by_margin = search(sort_by="margin")
    assert [item["margin"] for item in by_margin] == [6056, 2000, 85, None, None]
    assert ids(by_margin)[:3] == ["frances", "espanol", "aleman"]
    by_roi = search(sort_by="roi", min_margin=1)
    assert ids(by_roi) == ["frances", "espanol", "aleman"]
    assert [round(item["roi"], 3) for item in by_roi] == [0.282, 0.25, 0.003]
    assert ids(search(min_margin=500)) == ["espanol", "frances"]
    # Un coche que ya está en España solo cuesta su precio.
    assert ids(search(sort_by="total_cost", sort_order="asc"))[:2] == ["espanol", "espanol_sin_comparables"]


def test_repeated_ads_are_listed_once(committed_session) -> None:
    ads = [
        _seed_one(committed_session, listing_kwargs={"source_listing_id": city, "status": "ACTIVE"})[1]
        for city in ("sevilla", "madrid")
    ]
    ads[1].duplicate_of_id = ads[0].id
    committed_session.commit()

    page = client.get("/api/v1/listings").json()
    assert (page["total"], [item["source_listing_id"] for item in page["items"]]) == (1, ["sevilla"])
    # Un favorito o un enlace guardado al anuncio repetido sigue abriendo.
    assert client.get(f"/api/v1/listings/{ads[1].id}").status_code == 200
