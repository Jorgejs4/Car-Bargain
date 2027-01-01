"""Precio máximo de compra y valoración de un coche metido a mano."""

import pytest
from app.engines.offer import offer_terms
from app.main import app
from app.services import manual_valuation
from fastapi.testclient import TestClient

from tests import helpers

client = TestClient(app)

CAR = {"brand": "BMW", "model": "320d", "year": 2019, "mileage": 60000, "fuel": "diesel", "power_kw": 135, "transmission": "automatic"}


@pytest.fixture(autouse=True)
def _no_cache():
    manual_valuation.clear_cache()
    yield
    manual_valuation.clear_cache()


def _seed(db, *, brand="BMW", country="ES", cars=10, first=0):
    vehicle = helpers.make_vehicle(db, brand=brand)
    for i in range(first, first + cars):
        listing = helpers.make_listing(db, vehicle=vehicle, country=country)
        helpers.make_snapshot(db, listing, price=20000 + i * 100, mileage=55000 + i * 1000)
    db.commit()


def test_values_a_car_with_every_spelling_of_its_brand(committed_session) -> None:
    _seed(committed_session, brand="BMW", cars=5)
    _seed(committed_session, brand="Bmw", cars=5, first=5)  # otros cinco coches

    body = client.post("/api/v1/valuation", json=CAR | {"country": "DE", "price": 15000}).json()

    spain = body["analysis"]["markets"]["ES"]
    assert spain["comparables"] == 10
    assert body["offer"]["sale_price"] == spain["sale_value"] > 0
    assert body["offer"]["costs"]["transport"] == 800
    assert body["offer"]["origin_vat_rate"] == 0.19
    assert body["offer"]["registration_tax_rate"] == 0.1475  # sin CO2, el tipo máximo


def test_without_comparables_there_is_no_sale_price(committed_session) -> None:
    body = client.post("/api/v1/valuation", json=CAR).json()

    assert body["analysis"]["markets"] == {}
    assert body["offer"]["sale_price"] is None
    assert "suspicious_price" not in body["analysis"]["warnings"]


@pytest.mark.parametrize("change", [{"year": 3000}, {"mileage": -1}, {"fuel": "agua"}, {"country": "US"}])
def test_rejects_impossible_data(change) -> None:
    assert client.post("/api/v1/valuation", json=CAR | change).status_code == 422


def test_spanish_car_has_no_import_costs() -> None:
    terms = offer_terms(sale_price=20000, country="ES", co2_g_km=None, fuel="diesel", year=2019)

    assert terms["registration_tax_rate"] == 0
    assert [terms["costs"][name] for name in ("transport", "inspection", "fees")] == [0, 0, 0]


def test_listing_detail_brings_the_offer_terms(committed_session) -> None:
    vehicle = helpers.make_vehicle(committed_session)
    listing = helpers.make_listing(committed_session, vehicle=vehicle, country="FR")
    helpers.make_snapshot(committed_session, listing, raw_data={"co2_g_km": 150})
    committed_session.commit()

    offer = client.get(f"/api/v1/listings/{listing.id}").json()["offer"]

    assert offer["country"] == "FR"
    assert offer["sale_price"] is None
    assert offer["registration_tax_rate"] == 0.0475


def test_a_big_model_gives_a_price_without_knowing_the_details(committed_session) -> None:
    # Con 30 coches o más se usa el modelo aprendido, que cuenta lo que falta como distinto.
    vehicle = helpers.make_vehicle(committed_session)
    for i in range(40):
        listing = helpers.make_listing(committed_session, vehicle=vehicle, country="ES")
        helpers.make_snapshot(
            committed_session, listing, price=20000 + i * 50, mileage=50000 + i * 500,
            raw_data={"specs": {"generation": 8, "body": 2}},
        )
    committed_session.commit()

    body = client.post("/api/v1/valuation", json=CAR | {"version": "Titulo"}).json()

    assert body["offer"]["sale_price"] == pytest.approx(20500, rel=0.1)


@pytest.mark.parametrize("cars, learned", [(10, False), (40, True)])
def test_a_listing_shows_the_cars_it_was_compared_with(committed_session, cars, learned) -> None:
    _seed(committed_session, cars=cars)
    mine = helpers.make_listing(committed_session, vehicle=helpers.make_vehicle(committed_session), country="DE")
    helpers.make_snapshot(committed_session, mine, price=15000, mileage=60000)
    committed_session.commit()

    body = client.get(f"/api/v1/listings/{mine.id}/comparables").json()

    assert body["learned"] is learned
    spain = body["markets"]["ES"]
    assert spain["total"] == cars
    assert len(spain["cars"]) == 8
    assert mine.id not in [car["id"] for car in spain["cars"]]
    assert client.get("/api/v1/listings/999999/comparables").status_code == 404
