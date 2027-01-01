"""Modelos por país, modelo europeo, costes de importación y reparaciones."""

import math
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pytest
from app.engines.import_costs import (
    estimate_import,
    rules_outdated,
    supported_destinations,
)
from app.engines.repairs import RepairEstimate, estimate_repairs
from app.engines.resale_costs import estimate_resale
from app.engines.valuation import (
    MAX_COMPARABLE_AGE,
    MarketModels,
    MarketRow,
    _listing_values,
    analyze,
    find_duplicates,
    score_all,
)
from app.models import Listing
from app.services.listings_query import (
    get_listing_detail,
    list_listings,
    vehicle_market,
)
from app.services.reanalysis import reanalyze_stored_text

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
    rows = [car, *_market("ES", 20_000, 100, n=18), *_market("DE", 14_000, 10), *_market("FR", 15_000, 20)]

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
        car, MarketModels([car, *_market("ES", 18_000, 20, n=8), *_market("FR", 19_000, 30, n=8)])
    )
    spain, france = analysis["destinations"]

    # 800 transporte + 150 ITV + 100 gestión; CO₂ 115 no paga matriculación.
    assert (spain["country"], spain["total_cost"], spain["margin"]) == ("ES", 13_050, 4_950)
    # De las matriculaciones de 2018 no hay baremo francés: sin él no se da margen.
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


@pytest.mark.parametrize(("price", "suspicious"), [(10_000, True), (14_000, False)])
def test_a_price_too_good_to_be_true_is_not_an_opportunity(price, suspicious) -> None:
    car = _row(1, "ES", price)
    analysis = analyze(car, MarketModels([car, *_market("ES", 20_000, 10, n=12)]))

    assert ("suspicious_price" in analysis["warnings"]) is suspicious
    assert (_listing_values(car, analysis)["net_margin"] is None) is suspicious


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
    assert "BE" not in supported_destinations()
    with pytest.raises(ValueError, match="BE"):
        estimate_import(source_country="DE", target_country="BE", price_eur=10_000)


def _tax(target: str, today: date, **car) -> float | None:
    estimate = estimate_import(
        source_country="ES", target_country=target, price_eur=20_000, today=today, **car
    )
    return estimate and estimate.registration_tax


@pytest.mark.parametrize(
    ("car", "expected"),
    [
        # Ejemplo de la administración francesa: de 2023, 175 g/km y 26 meses, 5.373 €.
        ({"year": 2023, "co2_g_km": 175, "weight_kg": 1500}, 7462 * 0.72),
        ({"year": 2023, "co2_g_km": 175, "weight_kg": 1900}, (7462 + 1000) * 0.72),
        ({"year": 2023, "co2_g_km": 400, "weight_kg": 2500}, 50_000 * 0.72),  # tope
        ({"year": 2023, "co2_g_km": 110, "weight_kg": 1500}, 0),
        ({"year": 2014, "co2_g_km": 250}, 0),
        ({"year": 2023, "fuel": "electric"}, 0),
        ({"year": 2023, "co2_g_km": 175}, None),  # falta el peso
        ({"year": 2023, "weight_kg": 1500}, None),  # falta el CO₂
        ({"year": 2018, "co2_g_km": 130, "weight_kg": 1500}, None),  # sin baremo leído
        ({"co2_g_km": 130, "weight_kg": 1500}, None),
    ],
)
def test_french_tax(car, expected) -> None:
    tax = _tax("FR", date(2026, 2, 15), **car)
    assert tax == (None if expected is None else pytest.approx(expected, abs=0.01))


@pytest.mark.parametrize(
    ("car", "expected"),
    [
        # 2018: 2077 + 32 g x 139 = 6525, la más baja hasta 2020. A los 96 meses queda el 23,5 %.
        ({"year": 2018, "co2_g_km": 130, "fuel": "petrol"}, 6525 * 0.235),
        # Diésel: 67 g x 87,38 más en 2018; la de 2019 saldría más cara.
        ({"year": 2018, "co2_g_km": 130, "fuel": "diesel"}, (6525 + 67 * 87.38) * 0.235),
        ({"year": 2018}, None),
        ({"year": 2012, "co2_g_km": 130}, None),
    ],
)
def test_dutch_tax(car, expected) -> None:
    tax = _tax("NL", date(2026, 12, 27), **car)
    assert tax == (None if expected is None else pytest.approx(expected, abs=0.01))


def test_italian_tax_depends_on_power() -> None:
    today = date(2026, 12, 27)
    assert _tax("IT", today, power_kw=50) == pytest.approx(196.05, abs=0.01)
    assert _tax("IT", today, power_kw=140) == pytest.approx(639.17, abs=0.01)
    assert _tax("IT", today) is None


def test_tax_rules_change_with_the_year() -> None:
    def version(today: date) -> str:
        return estimate_import(
            source_country="DE", target_country="ES", price_eur=10_000, today=today
        ).rules_version

    assert version(date(2026, 12, 31)) == "ES_2026"
    assert version(date(2027, 1, 1)) == "ES_2027"
    # Un año sin revisar usa las últimas reglas y lo avisa.
    assert version(date(2028, 1, 1)) == "ES_2027"
    assert [rules_outdated(date(year, 6, 1)) for year in (2027, 2028)] == [False, True]


def test_net_margin_pays_vat_preparation_and_warranty() -> None:
    costs = estimate_resale(sale_price=18_000, purchase_price=12_000)
    assert costs.vat == pytest.approx(1_041.32)  # 21 % incluido en los 6.000 de diferencia
    assert costs.total == pytest.approx(1_041.32 + 250 + 350 + 150)
    # Vendiendo con pérdidas no hay IVA que pagar.
    assert estimate_resale(sale_price=10_000, purchase_price=12_000).vat == 0


def test_repairs_only_count_what_the_seller_declares() -> None:
    """Las fotos avisan, pero no mueven el precio: el detector se equivoca a veces."""
    assert estimate_repairs(["has_rust", "has_cosmetic_damage"]).damages == ("roces", "óxido")
    assert estimate_repairs(None).cost == 0


def test_score_all_writes_the_analysis(db_session) -> None:
    ids = {}
    for country, price in (("DE", 12_000), ("ES", 18_000)):
        for i in range(9):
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

    assert result["listings"] == 19
    assert result["excluded"] == 1
    german = db_session.get(Listing, ids["DE", 0])
    assert float(german.predicted_price) == pytest.approx(12_000, abs=5)
    assert float(german.predicted_price_es) == pytest.approx(18_000, abs=5)
    assert float(german.cross_border_margin) == pytest.approx(4_950, abs=5)
    # Perfil publicado, un particular: preparar y vender (400) e IRPF del 19 % sobre 4.800.
    assert float(german.net_margin) == pytest.approx(3_638, abs=5)
    assert german.roi == pytest.approx(3_638 / 13_050, abs=1e-3)
    # Un profesional con NIF-IVA, si el concesionario factura en régimen general.
    assert german.market_analysis["profiles"]["professional"]["net_margin"] == pytest.approx(2_992, abs=5)
    assert result["opportunities"] == 9
    assert german.market_analysis["cheapest"] == ["DE", "ES"]
    assert db_session.get(Listing, broken.id).predicted_price is None


def test_scores_do_not_depend_on_the_block_size(db_session, monkeypatch) -> None:
    ids = []
    for i in range(11):
        listing = helpers.make_listing(
            db_session,
            vehicle=helpers.make_vehicle(db_session, model="320"),
            country="ES",
            text_signals=CLEAN,
        )
        helpers.make_snapshot(db_session, listing, price=15_000 + 100 * i, mileage=50_000 + i)
        ids.append(listing.id)

    def run(block: int) -> tuple:
        monkeypatch.setattr("app.engines.valuation._SAVE_BLOCK", block)
        result = score_all(db_session)
        prices = [db_session.get(Listing, i).predicted_price for i in ids]
        return result["scored"], result["opportunities"], prices

    whole = run(500)
    assert whole[0] == 11
    assert None not in whole[2]
    assert run(4) == whole
    assert run(11) == whole


def test_unread_ads_never_get_an_import_margin(db_session) -> None:
    unread = helpers.make_listing(db_session, vehicle=helpers.make_vehicle(db_session, model="320"))
    helpers.make_snapshot(db_session, unread, price=12_000)
    for i in range(8):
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


def test_a_margin_needs_enough_cars_like_it_in_the_country_of_sale() -> None:
    """Con 3 o 4 comparables, casi la mitad del margen anunciado no existía."""
    car = _row(1, "DE", 12_000)
    few = analyze(car, MarketModels([car, *_market("ES", 18_000, 20, n=7)]))
    assert few["markets"]["ES"]["value"] == 18_000  # se enseña como orientación
    assert few["destinations"] == []

    enough = analyze(car, MarketModels([car, *_market("ES", 18_000, 20, n=8)]))
    assert enough["destinations"][0]["margin"] == 4_950


def test_the_sale_is_priced_to_compete_not_at_the_average() -> None:
    car = _row(1, "DE", 12_000)
    ads = [_row(20 + i, "ES", 15_000 + 500 * i, km=None) for i in range(9)]
    analysis = analyze(car, MarketModels([car, *ads]))
    assert analysis["markets"]["ES"]["value"] == 17_000
    assert analysis["markets"]["ES"]["sale_value"] == 15_500
    assert analysis["destinations"][0]["sale_value"] == 15_500


def test_wider_search_when_the_closest_cars_are_too_few() -> None:
    near = _market("ES", 18_000, 20, n=4)
    older = [_row(40 + i, "ES", 14_000, year=2015, km=None) for i in range(6)]
    assert MarketModels([*near, *older]).local(_row(1, "DE", 12_000))["ES"].comparables == 10


def test_spanish_cars_have_a_margin_without_import_costs(db_session) -> None:
    listings = []
    for i in range(9):
        listing = helpers.make_listing(
            db_session,
            vehicle=helpers.make_vehicle(db_session, model="320"),
            country="ES",
            text_signals=CLEAN,
        )
        price = 14_000 if i == 0 else 18_000
        helpers.make_snapshot(db_session, listing, price=price, mileage=50_000 + i)
        listings.append(listing)

    score_all(db_session)

    assert float(listings[0].margin) == pytest.approx(4_000, abs=5)
    assert listings[0].total_cost_es is None


def test_the_same_car_in_several_branches_is_one_offer(db_session) -> None:
    """Flexicar y otras cadenas anuncian cada coche en todas sus ciudades."""
    from app.models import ListingStatus

    def ad(source_id: str, price: float, mileage: int = 130_948, country: str = "ES", **kwargs) -> Listing:
        listing = helpers.make_listing(
            db_session,
            vehicle=helpers.make_vehicle(db_session, model="320"),
            source_listing_id=source_id,
            country=country,
            text_signals=CLEAN,
            **kwargs,
        )
        helpers.make_snapshot(db_session, listing, price=price, mileage=mileage)
        return listing

    retired = ad("retirado", 14_000, status=ListingStatus.STALE)
    sevilla = ad("sevilla", 15_000)
    madrid = ad("madrid", 15_000)
    cheaper = ad("valencia", 14_800)
    # Otro precio muy distinto, otro país u otros kilómetros: no es el mismo anuncio.
    others = [
        ad("canarias", 12_000),
        ad("italia", 15_000, country="IT"),
        ad("otro", 15_000, mileage=130_949),
        # Con kilómetros redondos coincidir es fácil: ha de ser igual el precio.
        ad("redondo-a", 15_000, mileage=130_000),
        ad("redondo-b", 15_100, mileage=130_000),
    ]

    score_all(db_session)

    # Se queda el activo más barato, y uno retirado no tapa a los que siguen a la venta.
    assert cheaper.duplicate_of_id is None
    assert {retired.duplicate_of_id, sevilla.duplicate_of_id, madrid.duplicate_of_id} == {cheaper.id}
    assert [other.duplicate_of_id for other in others] == [None] * 5


def test_repeated_ads_do_not_count_as_comparables_at_another_price() -> None:
    copies = [_row(10 + i, "ES", 19_490 + 100 * i, km=130_948) for i in range(4)]
    models = MarketModels([*copies, *_market("ES", 15_000, 30, n=3)])
    assert models.local(copies[0])["ES"].comparables == 3


def test_photos_move_the_value_between_similar_cars() -> None:
    plain = _market("ES", 18_000, 20, n=8)
    market = [replace(car, photo_value=0.0) for car in plain]

    def value(note: float | None, cars: list[MarketRow]) -> float:
        car = _row(1, "ES", 15_000, photo_value=note)
        return MarketModels([car, *cars]).local(car)["ES"].value

    base = value(None, market)
    assert value(0.05, market) == pytest.approx(base * math.exp(0.05))
    assert value(-0.05, market) == pytest.approx(base * math.exp(-0.05))
    assert value(-3.0, market) == pytest.approx(base * math.exp(-0.25))  # con tope
    assert value(0.05, plain) == pytest.approx(base)  # comparables sin nota: no se ajusta


def test_photo_effect_is_relative_to_the_model() -> None:
    cars = [_row(i, "ES", 18_000, km=100_000 + i, photo_value=2.0) for i in range(2, 12)]
    car = _row(1, "ES", 18_000, photo_value=2.1)
    assert analyze(car, MarketModels([car, *cars]))["photo_effect"] == pytest.approx(0.1052, abs=1e-4)
    assert analyze(_row(1, "ES", 18_000), MarketModels(cars))["photo_effect"] is None


def test_old_prices_are_not_comparables(db_session) -> None:
    """Un anuncio que nadie ve desde hace meses no dice a cuánto se vende hoy."""
    vehicle = helpers.make_vehicle(db_session)
    now = datetime.now(timezone.utc)
    ads = []
    for i in range(10):
        ad = helpers.make_listing(db_session, vehicle=vehicle, country="ES", text_signals=CLEAN)
        old = i >= 5
        ad.last_seen_at = now - (MAX_COMPARABLE_AGE + timedelta(days=1) if old else timedelta(days=30))
        helpers.make_snapshot(db_session, ad, price=20_000 if old else 15_000 + i, mileage=None)
        ads.append(ad)

    score_all(db_session)
    db_session.refresh(ads[0])

    spain = ads[0].market_analysis["markets"]["ES"]
    assert spain["comparables"] == 4
    assert spain["value"] < 15_010


def _offers(db_session, ads) -> list[Listing]:
    """Un anuncio por cada (país, precio, km, extra) y los puntúa a todos."""
    listings = []
    for country, price, mileage, extra in ads:
        listing = helpers.make_listing(
            db_session,
            vehicle=helpers.make_vehicle(db_session, model="320"),
            country=country,
            text_signals=CLEAN,
        )
        helpers.make_snapshot(db_session, listing, price=price, mileage=mileage, raw_data=extra)
        listings.append(listing)
    score_all(db_session)
    return listings


def test_the_same_car_in_several_countries_is_one_offer(db_session) -> None:
    belgium, spain, france = _offers(
        db_session, [(country, 15_000, 44_101, None) for country in ("BE", "ES", "FR")]
    )
    # Se enseña el de España, que no paga importación.
    assert spain.duplicate_of_id is None
    assert {belgium.duplicate_of_id, france.duplicate_of_id} == {spain.id}


@pytest.mark.parametrize(
    ("price", "mileage", "extra"),
    [
        (15_100, 44_101, None),  # otro precio
        (15_000, 44_102, None),  # otros kilómetros
        (15_000, 44_101, {"power_kw": 110}),
        (15_000, 44_101, {"fuel": "petrol"}),
    ],
)
def test_different_cars_abroad_are_not_mixed(db_session, price, mileage, extra) -> None:
    ads = _offers(db_session, [("DE", 15_000, 44_101, None), ("BE", price, mileage, extra)])
    assert [ad.duplicate_of_id for ad in ads] == [None, None]


@pytest.mark.parametrize("mileage", [10, 44_000])
def test_round_or_tiny_mileage_abroad_proves_nothing(db_session, mileage) -> None:
    ads = _offers(db_session, [(country, 15_000, mileage, None) for country in ("DE", "BE")])
    assert [ad.duplicate_of_id for ad in ads] == [None, None]


def test_same_car_with_the_cash_price_read_in_only_one_ad() -> None:
    unread = _row(1, "ES", 20000, km=51234)
    read = _row(2, "ES", 23000, km=51234, financed_price=20000)

    # Cuenta una vez, con el precio al contado.
    assert find_duplicates([unread, read]) == {1: 2}


def test_filler_prices_are_not_comparables() -> None:
    market = _market("ES", 15000, 1, 8)
    filler = _row(99, "ES", 999999)
    models = MarketModels([*market, filler])

    assert models.local(market[0])["ES"].comparables == 7
    assert "suspicious_price" in analyze(filler, models)["warnings"]


def test_cars_written_like_this_one_weigh_more() -> None:
    old = [_row(i, "ES", 20_000 + i, km=None, version="50 TFSIe Advanced") for i in range(1, 7)]
    new = [_row(i, "ES", 30_000 + i, km=None, version="e-hybrid Black line") for i in range(11, 20)]
    models = MarketModels([*old, *new])

    # Hay más de la generación nueva, pero la vieja se valora con las suyas.
    assert models.local(old[0])["ES"].value < 21_000
    assert models.local(new[0])["ES"].value > 30_000


@pytest.mark.parametrize(
    ("second", "repeated"),
    [
        ({}, True),
        ({"km": None}, True),
        ({"price": 41_000}, False),
        ({"version": "Life 1.5"}, False),
        ({"country": "DE"}, False),
        ({"km": 5_000}, False),
    ],
)
def test_identical_brand_new_cars_count_once(second, repeated) -> None:
    first = _row(1, "ES", 40_000, km=1, version="R-Line 1.5")
    other = MarketRow(**{**{f: getattr(first, f) for f in first.__slots__}, "listing_id": 2, **second})

    assert find_duplicates([first, other]) == ({2: 1} if repeated else {})


def test_sale_price_needs_close_comparables_that_agree() -> None:
    car = _row(1, "ES", 15_000)
    steady = _market("ES", 18_000, 10, 8)
    assert MarketModels([car, *steady]).local(car)["ES"].sale_value == 18_000

    # Casi todos de tres años antes: hay ocho, pero solo tres muy parecidos.
    old = [_row(i, "ES", 14_500 + i, km=None, year=2015) for i in range(20, 25)]
    few = MarketModels([car, *_market("ES", 18_000, 10, 3), *old]).local(car)["ES"]
    assert few.sale_value is None and few.value

    # La mitad pide el doble que la otra: mezcla coches distintos.
    apart = MarketModels([car, *_market("ES", 12_000, 10, 4), *_market("ES", 24_000, 20, 4)])
    assert apart.local(car)["ES"].sale_value is None


def test_unregistered_car_is_not_an_opportunity() -> None:
    cars = _market("ES", 40_000, start=10, n=12)
    for km, expected in ((10, False), (20_000, True)):
        car = _row(1, "ES", 30_000, km=km)
        analysis = analyze(car, MarketModels([car, *cars]))
        assert ("unregistered" in analysis["warnings"]) is not expected
        assert (_listing_values(car, analysis)["net_margin"] is not None) is expected


def test_stored_text_is_reanalyzed_without_refetching(db_session) -> None:
    listing = helpers.make_listing(db_session, vehicle=helpers.make_vehicle(db_session))
    listing.text_signals = {"analyzer_version": "old", "detail_fetched": True}
    helpers.make_snapshot(db_session, listing, description="Unfallfahrzeug, Seitenwand beschädigt.")
    db_session.commit()
    assert reanalyze_stored_text(db_session) == 1
    db_session.refresh(listing)
    assert listing.text_signals["has_accident"] and listing.text_signals["detail_fetched"]
    assert reanalyze_stored_text(db_session) == 0


def test_seller_fees_lower_the_margins() -> None:
    cars = _market("ES", 18_000, 20, n=8)

    def values(fees: float) -> dict:
        car = _row(1, "DE", 12_000, seller_fees=fees)
        analysis = analyze(car, MarketModels([car, *cars]))
        return _listing_values(car, analysis)

    free, charged = values(0), values(500)
    assert charged["total_cost_es"] == free["total_cost_es"] + 500
    assert charged["cross_border_margin"] == free["cross_border_margin"] - 500
    assert charged["net_margin"] < free["net_margin"]


def test_impossible_prices_are_neither_valued_nor_comparables() -> None:
    market = _market("ES", 18_000, 10, n=10)
    filler = _row(1, "ES", 999_999, km=None)
    instalment = _row(2, "ES", 300, km=None)
    old = _row(3, "ES", 900, year=2001, km=None)  # barato, pero no hay con qué comparar su año
    dear = _row(4, "ES", 150_000, km=None)  # caro de verdad: menos de diez veces su modelo
    wreck = _row(5, "ES", 300, km=None, has_problem=True)
    models = MarketModels([*market, filler, instalment, old, dear, wreck])

    assert models.impossible == {1, 2}
    assert not {1, 2} & {row.listing_id for row in models.pool("BMW", "320")}
    assert analyze(filler, models)["excluded"] == "impossible_price"
    assert analyze(filler, models)["markets"] == {}


def test_few_ads_do_not_make_a_price_impossible() -> None:
    assert not MarketModels([*_market("ES", 18_000, 10), _row(1, "ES", 999_999)]).impossible


def test_impossible_prices_are_not_shown(db_session) -> None:
    for i, price in enumerate([18_000] * 9 + [999_999]):
        vehicle = helpers.make_vehicle(db_session, model="320")
        listing = helpers.make_listing(db_session, vehicle=vehicle, country="ES", text_signals=CLEAN)
        helpers.make_snapshot(db_session, listing, price=price, mileage=50_000 + i * 1_000)

    assert score_all(db_session)["impossible_prices"] == 1

    items, total = list_listings(db_session)
    assert total == 9
    assert max(item["price"] for item in items) == 18_000
    assert get_listing_detail(db_session, listing.id) is None
    assert vehicle_market(db_session, listing.vehicle_id)["count"] == 0
