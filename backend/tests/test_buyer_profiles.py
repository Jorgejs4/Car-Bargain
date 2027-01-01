"""Margen neto según quién compra."""

from app.engines.import_costs import estimate_import
from app.engines.resale_costs import (
    BUYERS,
    current_rules,
    estimate_resale,
    income_tax_on,
)
from app.main import app
from app.models import Listing
from fastapi.testclient import TestClient

from tests import helpers

client = TestClient(app)


def _total(buyer, **kwargs):
    car = {"sale_price": 20_000, "purchase_price": 14_000, "country": "DE", "import_cost": 1_000} | kwargs
    return estimate_resale(buyer=buyer, **car)


def test_a_particular_pays_no_vat_nor_warranty_but_taxes_the_gain() -> None:
    costs = _total("particular")

    assert (costs.vat, costs.warranty, costs.transfer_tax) == (0, 0, 0)
    assert costs.income_tax == round((20_000 - 14_000 - 1_000 - 150) * 0.19, 2)


def test_a_particular_buying_from_another_pays_transfer_tax() -> None:
    assert _total("particular", private_seller=True).transfer_tax == 560


def test_a_foreign_dealer_may_not_allow_the_margin_scheme() -> None:
    with_id, without_id = _total("professional"), _total("professional_no_vat_id")

    assert with_id.vat == without_id.vat == round(20_000 * 0.21 / 1.21, 2)
    assert with_id.vat_refund == round(14_000 - 14_000 / 1.19, 2)
    assert without_id.vat_refund == 0


def test_private_and_spanish_sellers_keep_the_margin_scheme() -> None:
    expected = round(6_000 * 0.21 / 1.21, 2)

    assert _total("professional_no_vat_id", private_seller=True).vat == expected
    assert _total("professional_no_vat_id", country="ES").vat == expected


def test_the_api_filters_and_sorts_by_the_chosen_buyer(committed_session) -> None:
    vehicle = helpers.make_vehicle(committed_session)
    listing = helpers.make_listing(committed_session, vehicle=vehicle)
    helpers.make_snapshot(committed_session, listing)
    stored = committed_session.get(Listing, listing.id)
    stored.net_margin, stored.cross_border_margin, stored.predicted_price_es = 3000, 4000, 14000
    stored.market_analysis = {
        "profiles": {
            buyer: {"net_margin": net, "resale_costs": {"total": 4000 - net}}
            for buyer, net in zip(BUYERS, (3000, 900, -500), strict=True)
        }
    }
    committed_session.commit()

    def ids(buyer):
        query = {"only_opportunities": True, "sort_by": "net_margin"} | ({"buyer": buyer} if buyer else {})
        return [(i["net_margin"], i["buyer"]) for i in client.get("/api/v1/listings", params=query).json()["items"]]

    assert ids(None) == [(3000, "particular")]
    assert ids("professional") == [(900, "professional")]
    assert ids("professional_no_vat_id") == []
    detail = client.get(f"/api/v1/listings/{listing.id}", params={"buyer": "professional"}).json()
    assert detail["net_margin"] == 900


def test_transfer_tax_depends_on_the_buyer_region() -> None:
    assert _total("particular", private_seller=True, region="GA").transfer_tax == 1_120
    assert _total("particular", private_seller=True, region="??").transfer_tax == 560


def test_income_tax_follows_the_savings_scale() -> None:
    scale = current_rules().income_tax_scale
    assert income_tax_on(-500, scale) == 0
    assert income_tax_on(6_000, scale) == 1_140
    assert income_tax_on(50_000, scale) == 10_380
    assert income_tax_on(310_000, scale) == 74_880


def test_the_region_changes_the_published_figures(committed_session) -> None:
    listing = helpers.make_listing(committed_session, vehicle=helpers.make_vehicle(committed_session), country="DE")
    listing.seller_type = "private"
    listing.net_margin = 2_000
    listing.cross_border_margin = 3_000
    listing.estimated_import_cost = 1_000
    listing.total_cost_es = 11_000
    listing.predicted_price_es = 14_000
    listing.market_analysis = {"regions": {"CT": {"particular": 300, "import_cost": 1_125}}}
    helpers.make_snapshot(committed_session, listing, price=10_000)
    committed_session.commit()

    def row(region):
        items = client.get("/api/v1/listings", params={"buyer_region": region}).json()["items"]
        return items[0]

    assert (row("MD")["net_margin"], row("MD")["total_cost_es"]) == (2_000, 11_000)
    catalonia = row("CT")
    assert (catalonia["net_margin"], catalonia["total_cost_es"], catalonia["cross_border_margin"]) == (
        300,
        11_125,
        2_875,
    )
    assert client.get("/api/v1/listings", params={"buyer_region": "CT", "min_net_margin": 500}).json()["total"] == 0


def test_a_high_emission_car_pays_more_to_register_in_some_regions() -> None:
    def tax(region):
        return estimate_import(
            source_country="DE", target_country="ES", price_eur=10_000, co2_g_km=210, region=region
        ).registration_tax

    assert (tax("AN"), tax("CT"), tax("")) == (1_475, 1_600, 1_475)
