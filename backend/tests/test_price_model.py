"""El precio aprendido de todos los anuncios de un modelo."""

import math
import random
from dataclasses import replace

import pytest
from app.engines import price_model
from app.engines.price_model import Estimate, PriceModel
from app.engines.valuation import MarketModels, MarketRow, _learned_valuation, analyze

LEVEL = {"ES": 1.10, "DE": 1.0, "FR": 1.05}


def _true_price(year: int, km: int, country: str) -> float:
    return 20_000 * LEVEL[country] * math.exp(0.09 * (year - 2018) - 0.03 * (km - 80_000) / 10_000)


def _car(listing_id: int, country: str, year: int, km: int, price: float | None = None, **data) -> MarketRow:
    return MarketRow(
        **{
            "listing_id": listing_id,
            "country": country,
            "price": price or _true_price(year, km, country),
            "brand": "BMW",
            "model": "320",
            "year": year,
            "km": km,
            "fuel": "diesel",
            "power_kw": 140.0,
            "co2_g_km": 115.0,
            "clean": True,
            "seller_type": "dealer",
            "version": "320d Touring",
        }
        | data
    )


@pytest.fixture()
def market() -> list[MarketRow]:
    """80 alemanes, 40 franceses y solo 6 españoles, con un 4 % de ruido en el precio."""
    rng = random.Random(1)
    cars = []
    for country, n in (("DE", 80), ("FR", 40), ("ES", 6)):
        for _ in range(n):
            car = _car(len(cars) + 1, country, rng.randint(2013, 2023), rng.randint(20, 200) * 1000 + rng.randint(1, 999))
            cars.append(replace(car, price=car.price * math.exp(rng.gauss(0, 0.04))))
    return cars


def test_a_country_with_few_cars_learns_from_the_others(market) -> None:
    car = _car(1000, "DE", 2019, 60_123, price=15_000)
    spain = MarketModels([*market, car]).local(car)["ES"]
    assert spain.value == pytest.approx(_true_price(2019, 60_123, "ES"), rel=0.05)
    assert spain.comparables < 8
    assert spain.sale_value is not None and spain.sale_value < spain.value


def test_its_own_ad_never_counts(market) -> None:
    """Quitarlo con la fórmula ha de dar lo mismo que aprender sin él."""
    car = market[0]
    with_it = PriceModel(market).estimate([car], ["DE"], [car.listing_id])[0]["DE"]
    without = PriceModel(market[1:]).estimate([car], ["DE"], [car.listing_id])[0]["DE"]
    assert with_it.value == pytest.approx(without.value, rel=0.005)
    assert with_it.sd == pytest.approx(without.sd, rel=0.05)


def test_a_repeated_ad_does_not_value_its_copy(market) -> None:
    cheap = _car(1000, "DE", 2019, 60_123, price=11_000)
    copy = replace(cheap, listing_id=1001)
    alone = MarketModels([*market, cheap]).local(cheap)["DE"].value
    models = MarketModels([*market, cheap, copy])
    assert len(models.duplicates) == 1
    assert [models.local(car)["DE"].value for car in (cheap, copy)] == [pytest.approx(alone)] * 2


def test_filler_prices_barely_count(market) -> None:
    car = _car(1000, "DE", 2019, 60_123)
    fair = MarketModels([*market, car]).local(car)["DE"].value
    fillers = [_car(2000 + i, "DE", 2019, 60_000 + 777 * i, price=90_000) for i in range(3)]
    assert MarketModels([*market, car, *fillers]).local(car)["DE"].value == pytest.approx(fair, rel=0.03)


def test_mistyped_mileage_is_ignored(market) -> None:
    models = MarketModels(market)
    typo = models.local(_car(1000, "DE", 2014, 235))["DE"].value
    unknown = models.local(_car(1001, "DE", 2014, None, price=9_000))["DE"].value
    assert typo == pytest.approx(unknown)


def test_the_sale_is_priced_as_a_dealer(market) -> None:
    """Quien importa vende como profesional, aunque compre a un particular."""
    private = [
        replace(car, listing_id=500 + i, km=car.km + 37, price=car.price * 0.9, seller_type="private")
        for i, car in enumerate(market)
    ]
    models = MarketModels([*market, *private])
    bought = {
        seller: models.local(_car(1000, "DE", 2019, 60_123, seller_type=seller))["ES"]
        for seller in ("dealer", "private")
    }
    assert bought["private"].value < 0.96 * bought["dealer"].value
    assert bought["private"].sale_value == pytest.approx(bought["dealer"].sale_value, rel=0.01)


def test_the_official_generation_separates_prices(market) -> None:
    # Misma versión y mismo año, pero la generación nueva vale más.
    cars = [
        replace(car, year=2019, price=20_000 * (1.3 if i % 2 else 1.0), specs={"generation": i % 2})
        for i, car in enumerate(market)
    ]
    models = MarketModels(cars)
    old, new = (
        models.local(_car(1000 + g, "DE", 2019, 80_000, specs={"generation": g}))["DE"].value for g in (0, 1)
    )
    assert new > 1.15 * old


def test_no_value_for_a_car_unlike_the_rest(market) -> None:
    electric = _car(1000, "DE", 2019, 60_123, fuel="electric")
    analysis = analyze(electric, MarketModels([*market, electric]))
    assert analysis["markets"] == {} and analysis["europe"] is None


def test_large_models_keep_cars_of_every_country(market, monkeypatch) -> None:
    monkeypatch.setattr(price_model, "MAX_CARS", 30)
    model = PriceModel(market)
    countries = [car.country for car in market if car.listing_id in model._position]
    assert len(countries) == 30
    assert countries.count("ES") == 6


@pytest.mark.parametrize(("sd", "sells"), [(0.13, True), (0.14, False)])
def test_sale_price_only_with_a_small_expected_error(sd: float, sells: bool) -> None:
    estimate = Estimate(math.log(20_000), math.log(20_000), sd)

    value = _learned_valuation([estimate], comparables=10, everywhere=40)

    assert (value.sale_value is not None) is sells
    if sells:  # la duda se descuenta entera del precio de venta
        assert value.sale_value == pytest.approx(20_000 * math.exp(-sd))
