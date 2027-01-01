"""Tests de la API REST de listings (Fase 4)."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.main import app
from app.models import (
    Listing,
    ListingEvent,
    ListingEventType,
    ListingSnapshot,
    ListingStatus,
)
from fastapi.testclient import TestClient
from sqlalchemy import select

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
        if listing.margin is not None:
            listing.net_margin = listing.margin - 1000
    committed_session.commit()

    def search(**params) -> list[dict]:
        return client.get("/api/v1/listings", params=params).json()["items"]

    ids = lambda items: [item["source_listing_id"] for item in items]
    by_margin = search(sort_by="margin")
    assert [item["margin"] for item in by_margin] == [6056, 2000, 85, None, None]
    assert ids(by_margin)[:3] == ["frances", "espanol", "aleman"]
    by_roi = search(sort_by="roi", min_margin=1)
    assert ids(by_roi) == ["frances", "espanol", "aleman"]
    assert [round(item["roi"], 3) for item in by_roi] == [0.235, 0.125, -0.036]
    # El mínimo para ser oportunidad se mira sobre lo que queda después de gastos.
    assert ids(search(sort_by="net_margin", only_opportunities=True)) == ["frances", "espanol"]
    assert ids(search(min_net_margin=1001)) == ["frances"]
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


def test_ad_data_wins_over_the_matched_vehicle(committed_session) -> None:
    """El vehículo emparejado agrupa anuncios de años, versiones y CO₂ distintos."""
    vehicle = helpers.make_vehicle(committed_session, year=2019, variant="Advance")
    vehicle.co2_g_km = 210
    own = helpers.make_listing(committed_session, vehicle=vehicle, country="DE")
    helpers.make_snapshot(
        committed_session,
        own,
        price=20_000,
        raw_data={"year": 2020, "variant": "M Sport", "co2_g_km": 110, "fuel": None},
    )
    bare = helpers.make_listing(committed_session, vehicle=vehicle)
    helpers.make_snapshot(committed_session, bare)
    committed_session.commit()

    def ids(**params) -> set[int]:
        page = client.get("/api/v1/listings", params=params).json()
        assert page["total"] == len(page["items"])
        return {item["id"] for item in page["items"]}

    assert ids(year_min=2020) == {own.id}
    assert ids(year_max=2019) == {bare.id}
    assert ids(variant="m sport") == {own.id}
    assert ids(variant="advance") == ids(fuel="diesel") == {own.id, bare.id}

    detail = client.get(f"/api/v1/listings/{own.id}").json()
    assert (detail["year"], detail["variant"], detail["fuel"]) == (2020, "M Sport", "diesel")
    assert (detail["vehicle"]["year"], detail["vehicle"]["co2_g_km"]) == (2020, 110)
    assert detail["import_breakdown"]["registration_tax"] == 0  # 110 g/km, exento
    assert client.get(f"/api/v1/listings/{bare.id}").json()["year"] == 2019


def test_total_survives_a_page_out_of_range(committed_session) -> None:
    listing = helpers.make_listing(committed_session, vehicle=helpers.make_vehicle(committed_session))
    helpers.make_snapshot(committed_session, listing)
    committed_session.commit()
    page = client.get("/api/v1/listings", params={"page": 5}).json()
    assert (page["items"], page["total"]) == ([], 1)


def test_days_on_sale_and_price_drops(committed_session) -> None:
    now = datetime.now(timezone.utc)
    for name, published, seen, first, price in (
        ("viejo", now - timedelta(days=90, hours=1), now - timedelta(days=2), 20_000, 17_500),
        ("sin_fecha", None, now - timedelta(days=30, hours=1), 15_000, 15_000),
        ("subido", now - timedelta(hours=5), now - timedelta(hours=1), 9_000, 9_500),
    ):
        _, listing = _seed_one(
            committed_session,
            listing_kwargs={"source_listing_id": name},
            snapshot_kwargs={"price": price},
        )
        listing.published_at, listing.first_seen_at, listing.initial_price = published, seen, first
    committed_session.commit()

    def search(**params) -> list[dict]:
        return client.get("/api/v1/listings", params=params).json()["items"]

    ads = search(sort_by="days_on_sale")
    assert [(ad["source_listing_id"], ad["days_on_sale"], ad["price_drop"]) for ad in ads] == [
        ("viejo", 90, 2500),
        ("sin_fecha", 30, None),
        ("subido", 0, None),
    ]
    assert [ad["source_listing_id"] for ad in search(min_days_on_sale=30, sort_by="price")] == [
        "viejo",
        "sin_fecha",
    ]
    assert [ad["source_listing_id"] for ad in search(price_dropped=True)] == ["viejo"]
    assert search(sort_by="price_drop")[0]["source_listing_id"] == "viejo"
    assert search(min_days_on_sale=10**9) == []

    # Un retirado cuenta hasta la última vez que se vio, no hasta hoy.
    gone = committed_session.scalar(select(Listing).where(Listing.source_listing_id == "viejo"))
    gone.status, gone.last_seen_at = "STALE", now - timedelta(days=80)
    committed_session.commit()
    assert search(status="STALE", min_days_on_sale=60) == []
    assert search(status="STALE", min_days_on_sale=10)[0]["days_on_sale"] == 10


def test_detail_says_where_else_the_car_is_advertised(committed_session) -> None:
    ads = [
        _seed_one(committed_session, listing_kwargs={"source_listing_id": c, "country": c})[1]
        for c in ("ES", "BE", "FR")
    ]
    ads[1].duplicate_of_id = ads[2].duplicate_of_id = ads[0].id
    committed_session.commit()

    def elsewhere(ad) -> list[str]:
        detail = client.get(f"/api/v1/listings/{ad.id}").json()
        return [other["country"] for other in detail["also_listed_in"]]

    assert elsewhere(ads[0]) == ["BE", "FR"]
    assert elsewhere(ads[1]) == ["ES", "FR"]


def test_counts_by_brand_and_model_follow_the_other_filters(committed_session) -> None:
    for i, (brand, model, price, status) in enumerate([
        ("BMW", "320d", 10000, ListingStatus.ACTIVE),
        ("Bmw", "320D", 30000, ListingStatus.ACTIVE),
        ("Audi", "A4", 12000, ListingStatus.ACTIVE),
        ("Audi", "A4", 12000, ListingStatus.REMOVED),
    ]):
        _seed_one(
            committed_session,
            vehicle_kwargs={"brand": brand, "model": model},
            listing_kwargs={"source_listing_id": f"C{i}", "status": status},
            snapshot_kwargs={"price": price},
        )

    def counts(query=""):
        rows = client.get(f"/api/v1/listings/counts{query}").json()
        return {(r["brand"], r["model"]): r["count"] for r in rows}

    assert counts() == {("bmw", "320d"): 2, ("audi", "a4"): 1}
    # Marca y modelo elegidos no recortan las cuentas; los demás filtros sí.
    assert counts("?brand=Audi&model=A4&price_max=20000") == {("bmw", "320d"): 1, ("audi", "a4"): 1}
    assert counts("?historical=true") == {("bmw", "320d"): 2, ("audi", "a4"): 2}
