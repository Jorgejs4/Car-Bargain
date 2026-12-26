"""Modelos por país, modelo europeo, costes de importación y reparaciones."""

import pytest
from app.engines.import_costs import estimate_import, supported_destinations
from app.engines.repairs import RepairEstimate, estimate_repairs
from app.engines.valuation import MarketModels, MarketRow, analyze, score_all
from app.models import Listing

from tests import helpers

CLEAN = {"deal_eligible": True, "has_problem": False, "cosmetic_types": []}


def _row(listing_id: int, country: str, price: float, **overrides) -> MarketRow:
    data = {
        "listing_id": listing_id,
        "country": country,
        "price": price,
        "brand": "BMW",
        "model": "320",
        "year": 2018,
        "km": 100_000,
        "fuel": "diesel",
        "power_kw": 140.0,
        "co2_g_km": 115.0,
        "clean": True,
    }
    return MarketRow(**(data | overrides))


def _market(country: str, price: float, start: int, n: int = 5) -> list[MarketRow]:
    # Sin km, cada anuncio cuenta como un coche distinto y no hay ajuste por uso.
    return [_row(start + i, country, price, km=None) for i in range(n)]


def test_each_country_has_its_own_value_and_cheapest_goes_first() -> None:
    car = _row(1, "DE", 12_000)
    rows = [car, *_market("DE", 14_000, 10), *_market("ES", 18_000, 20), *_market("FR", 16_000, 30)]

    analysis = analyze(car, MarketModels(rows))

    assert {c: m["value"] for c, m in analysis["markets"].items()} == {
        "DE": 14_000,
        "ES": 18_000,
        "FR": 16_000,
    }
    assert analysis["cheapest"] == ["DE", "FR", "ES"]
    assert analysis["own_value"] == 14_000
    assert analysis["own_basis"] == "local"


def test_european_model_is_not_dominated_by_the_country_with_most_ads() -> None:
    car = _row(1, "IT", 15_000)
    rows = [car, *_market("ES", 20_000, 100, n=60), *_market("DE", 14_000, 10), *_market("FR", 15_000, 20)]

    europe = MarketModels(rows).european(car)

    assert europe is not None
    assert europe.countries == 3
    assert europe.value == 15_000


def test_broken_cars_are_neither_valued_nor_used_as_comparables() -> None:
    car = _row(1, "DE", 12_000)
    broken = [_row(10 + i, "DE", 3_000, has_problem=True) for i in range(10)]
    models = MarketModels([car, *broken, *_market("DE", 14_000, 30, n=3)])

    assert models.local(car)["DE"].value == 14_000
    excluded = analyze(broken[0], models)
    assert excluded["excluded"] == "problem"
    assert excluded["markets"] == {}
    assert excluded["own_value"] is None


def test_no_value_without_enough_comparables() -> None:
    car = _row(1, "DE", 12_000)
    analysis = analyze(car, MarketModels([car, *_market("DE", 14_000, 10, n=2)]))
    assert analysis["own_value"] is None
    assert analysis["europe"] is None


def test_own_ad_is_not_its_own_comparable() -> None:
    car = _row(1, "DE", 5_000)
    assert MarketModels([car, *_market("DE", 14_000, 10, n=3)]).local(car)["DE"].comparables == 3


def test_newer_and_less_used_cars_are_worth_more() -> None:
    models = MarketModels([_row(10 + i, "DE", 14_000 + i) for i in range(5)])
    base = models.local(_row(1, "DE", 0))["DE"].value
    assert models.local(_row(1, "DE", 0, year=2019))["DE"].value > base
    assert models.local(_row(1, "DE", 0, km=60_000))["DE"].value > base


def test_different_fuel_is_not_comparable() -> None:
    models = MarketModels(_market("DE", 14_000, 10))
    assert models.local(_row(1, "DE", 12_000, fuel="petrol")) == {}


def test_unknown_fuel_is_not_comparable() -> None:
    models = MarketModels(_market("DE", 14_000, 10))
    assert models.local(_row(1, "DE", 12_000, fuel=None)) == {}


def test_same_car_posted_in_several_cities_counts_once() -> None:
    copies = [_row(10 + i, "ES", 19_490, km=130_948) for i in range(7)]
    models = MarketModels([*copies, *_market("ES", 15_000, 30, n=3)])

    assert models.local(copies[0])["ES"].comparables == 3
    assert models.local(_row(1, "ES", 16_000))["ES"].comparables == 4


def test_import_margin_only_where_taxes_are_modelled() -> None:
    car = _row(1, "DE", 12_000)
    analysis = analyze(
        car, MarketModels([car, *_market("ES", 18_000, 20), *_market("FR", 19_000, 30)])
    )
    spain, france = analysis["destinations"]

    # 800 transporte + 150 ITV + 100 gestión; CO₂ 115 no paga matriculación.
    assert (spain["country"], spain["total_cost"], spain["margin"]) == ("ES", 13_050, 4_950)
    assert (france["country"], france["costs_known"], france["margin"]) == ("FR", False, None)


def test_repairs_lower_the_value() -> None:
    repair = RepairEstimate(cost=600.0, damages=("abolladura",))
    car = _row(1, "DE", 12_000, repair=repair)
    analysis = analyze(car, MarketModels([car, *_market("DE", 14_000, 10)]))
    assert analysis["own_value"] == 13_400


def test_warnings() -> None:
    comps = [*_market("ES", 18_000, 20), *_market("DE", 18_000, 30)]
    cheap = _row(1, "DE", 4_000, co2_g_km=None, km=3_000)
    warnings = analyze(cheap, MarketModels(comps))["warnings"]
    assert warnings == ["suspicious_price", "new_vehicle_vat", "unknown_co2"]


@pytest.mark.parametrize(
    ("co2", "rate"),
    [(120, 0), (121, 0.0475), (159, 0.0475), (160, 0.0975), (199, 0.0975), (200, 0.1475), (None, 0.1475)],
)
def test_spanish_registration_tax_bands(co2, rate) -> None:
    estimate = estimate_import(source_country="DE", target_country="ES", price_eur=10_000, co2_g_km=co2)
    assert estimate.registration_tax == pytest.approx(10_000 * rate)


def test_electric_cars_pay_no_registration_tax() -> None:
    estimate = estimate_import(
        source_country="DE", target_country="ES", price_eur=30_000, fuel="electric"
    )
    assert estimate.registration_tax == 0


def test_unknown_destination_is_rejected() -> None:
    assert "FR" not in supported_destinations()
    with pytest.raises(ValueError, match="FR"):
        estimate_import(source_country="DE", target_country="FR", price_eur=10_000)


def test_repairs_count_each_damage_once_and_need_visible_damage() -> None:
    photos = {
        "has_visible_damage": True,
        "damage_types": ["óxido", "abolladura"],
        "interior_damage_types": ["tapicería dañada"],
    }
    assert estimate_repairs(["has_rust"], photos).damages == ("abolladura", "tapicería dañada", "óxido")
    assert estimate_repairs([], {"has_visible_damage": False, "damage_types": ["óxido"]}).cost == 0
    assert estimate_repairs(None, None).cost == 0


def test_score_all_writes_the_analysis(db_session) -> None:
    ids = {}
    for country, price in (("DE", 12_000), ("ES", 18_000)):
        for i in range(6):
            vehicle = helpers.make_vehicle(db_session, model="320")
            vehicle.co2_g_km = 115
            listing = helpers.make_listing(
                db_session, vehicle=vehicle, country=country, text_signals=CLEAN
            )
            helpers.make_snapshot(db_session, listing, price=price, mileage=50_000 + i)
            ids[country, i] = listing.id
    broken = helpers.make_listing(
        db_session,
        vehicle=helpers.make_vehicle(db_session, model="320"),
        text_signals={"deal_eligible": False, "has_problem": True},
    )
    helpers.make_snapshot(db_session, broken, price=2_000)

    result = score_all(db_session)

    assert result["listings"] == 13
    assert result["excluded"] == 1
    german = db_session.get(Listing, ids["DE", 0])
    assert float(german.predicted_price) == pytest.approx(12_000, abs=5)
    assert float(german.predicted_price_es) == pytest.approx(18_000, abs=5)
    assert float(german.cross_border_margin) == pytest.approx(4_950, abs=5)
    assert german.market_analysis["cheapest"] == ["DE", "ES"]
    assert db_session.get(Listing, broken.id).predicted_price is None


def test_unread_ads_never_get_an_import_margin(db_session) -> None:
    unread = helpers.make_listing(db_session, vehicle=helpers.make_vehicle(db_session, model="320"))
    helpers.make_snapshot(db_session, unread, price=12_000)
    for i in range(5):
        listing = helpers.make_listing(
            db_session,
            vehicle=helpers.make_vehicle(db_session, model="320"),
            country="ES",
            text_signals=CLEAN,
        )
        helpers.make_snapshot(db_session, listing, price=18_000, mileage=50_000 + i)

    score_all(db_session)

    row = db_session.get(Listing, unread.id)
    assert float(row.predicted_price_es) == pytest.approx(18_000, abs=10)
    assert row.cross_border_margin is None


def test_the_ad_own_data_wins_over_the_matched_vehicle(db_session) -> None:
    from app.engines.valuation import fetch_market_rows

    listing = helpers.make_listing(
        db_session, vehicle=helpers.make_vehicle(db_session, year=2018, fuel=None), text_signals=CLEAN
    )
    snapshot = helpers.make_snapshot(db_session, listing)
    snapshot.raw_data = {"year": 2019, "fuel": "hybrid", "power_kw": None}
    db_session.flush()

    (row,) = fetch_market_rows(db_session)
    assert (row.year, row.fuel, row.power_kw) == (2019, "hybrid", 135.0)


def test_auction_bids_are_not_prices(db_session) -> None:
    from app.engines.valuation import fetch_market_rows

    for title in ("BMW 520 D - ONLINE AUCTION", "BMW 520 con garantía hasta 2027"):
        listing = helpers.make_listing(
            db_session, vehicle=helpers.make_vehicle(db_session), text_signals=CLEAN
        )
        helpers.make_snapshot(db_session, listing, title=title)
    assert [row.auction for row in sorted(fetch_market_rows(db_session), key=lambda r: r.listing_id)] == [
        True,
        False,
    ]

    bid = _row(1, "DE", 9_000, auction=True)
    models = MarketModels([bid, *_market("DE", 14_000, 10)])
    assert models.local(_row(2, "DE", 12_000))["DE"].comparables == 5
    assert "auction" in analyze(bid, models)["warnings"]
