import json
from pathlib import Path

import httpx
import pytest
from scrapers.autoscout24.mapper import AutoScout24Mapper
from scrapers.autoscout24.parser import AutoScout24Parser, ParseError
from scrapers.autoscout24.scraper import AutoScout24Scraper

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "autoscout24" / "srp.json"


@pytest.fixture()
def fixture_state() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture()
def parser() -> AutoScout24Parser:
    return AutoScout24Parser()


@pytest.fixture()
def mapper() -> AutoScout24Mapper:
    return AutoScout24Mapper()


def _srp_html(state: dict) -> str:
    return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(state)}</script>'


def _listing_record(**overrides) -> dict:
    record = {
        "id": "17c65c53-eb28-4cf9-89c0-1f8c69c74567",
        "url": "/anuncios/citroen-c4-cactus-bluehdi-100-feel-diesel-blanco-cat_ma21mo20406-17c65c53-eb28-4cf9-89c0-1f8c69c74567",
        "images": ["https://img.as24/a.jpg", "https://img.as24/b.jpg"],
        "price": {"priceRaw": 3890, "priceFormatted": "€ 3.890"},
        "vehicle": {
            "make": "Citroen",
            "model": "C4 Cactus",
            "modelGroup": "C4 Cactus",
            "modelVersionInput": "BlueHDi 100 Feel",
            "transmission": "manual",
            "fuel": "Diésel",
            "mileageInKm": "220.957 km",
        },
        "location": {"countryCode": "ES", "zip": "28914", "city": "Leganés"},
        "seller": {"type": "Dealer", "companyName": "CARHAY LEGANES"},
        "vehicleDetails": [
            {"data": "220.957 km", "iconName": "mileage_odometer", "ariaLabel": "Kilometraje"},
            {"data": "manual", "iconName": "gearbox", "ariaLabel": "Transmisión"},
            {"data": "10/2015", "iconName": "calendar", "ariaLabel": "Año"},
            {"data": "Diésel", "iconName": "gas_pump", "ariaLabel": "Tipo de combustible"},
            {"data": "73 kW (99 CV)", "iconName": "speedometer", "ariaLabel": "Potencia"},
        ],
    }
    record.update(overrides)
    return record


# --- Parser ---


def test_parser_extracts_listings_from_real_fixture(parser) -> None:
    records = parser.parse(json.loads(FIXTURE.read_text(encoding="utf-8")))
    assert len(records) == 2
    first = records[0]
    assert first["id"] == "17c65c53-eb28-4cf9-89c0-1f8c69c74567"
    assert first["vehicle"]["make"] == "Citroen"
    assert first["price"]["priceRaw"] == 3890


def test_parser_extracts_from_html(parser, fixture_state) -> None:
    records = parser.parse(_srp_html(fixture_state))
    assert len(records) == 2


def test_parser_accepts_state_without_listings(parser) -> None:
    assert parser.parse({"props": {"pageProps": {}}}) == []
    assert parser.parse("{}") == []
    assert parser.parse({"props": {}}) == []


def test_parser_raises_on_unrecognized_html(parser) -> None:
    with pytest.raises(ParseError):
        parser.parse("<html><body>Hola</body></html>")


# --- Mapper ---


def test_mapper_maps_used_car(mapper) -> None:
    listing = mapper.map(_listing_record())
    assert listing.source == "autoscout24"
    assert listing.source_listing_id == "17c65c53-eb28-4cf9-89c0-1f8c69c74567"
    assert listing.brand == "Citroen"
    assert listing.model == "C4 Cactus"
    assert listing.variant == "BlueHDi 100 Feel"
    assert listing.year == 2015
    assert listing.mileage == 220957
    assert listing.power_kw == 73.0
    assert listing.fuel == "diesel"
    assert listing.transmission == "manual"
    assert listing.price == 3890
    assert listing.currency == "EUR"
    assert listing.seller_type == "dealer"
    assert listing.country == "ES"
    assert listing.city == "Leganés"
    assert listing.title == "Citroen C4 Cactus BlueHDi 100 Feel"
    assert listing.image_urls == ["https://img.as24/a.jpg", "https://img.as24/b.jpg"]


def test_mapper_cv_only_power(mapper) -> None:
    details = [{"data": "99 CV", "iconName": "speedometer", "ariaLabel": "Potencia"}]
    listing = mapper.map(_listing_record(vehicleDetails=details))
    assert listing.power_kw == pytest.approx(72.8, abs=0.1)


def test_mapper_private_seller(mapper) -> None:
    listing = mapper.map(_listing_record(seller={"type": "Private"}))
    assert listing.seller_type == "private"


def test_mapper_unknown_values_to_none(mapper) -> None:
    listing = mapper.map(
        _listing_record(
            vehicle={
                "make": "Citroen",
                "model": "C4 Cactus",
                "transmission": "Warp",
                "fuel": "Gravedad",
                "mileageInKm": "N/D",
            },
            vehicleDetails=[],
        )
    )
    assert listing.fuel is None
    assert listing.transmission is None
    assert listing.year is None
    assert listing.mileage is None


@pytest.mark.parametrize(
    "broken",
    [
        _listing_record(price={"priceFormatted": "€ 3.890"}),
        _listing_record(id=None),
        _listing_record(vehicle=None),
        _listing_record(vehicle={"make": "BMW"}),
        _listing_record(location={"zip": "28914"}),
    ],
    ids=["sin-precio", "sin-id", "sin-vehicle", "sin-modelo", "sin-pais"],
)
def test_mapper_rejects_invalid_records(mapper, broken) -> None:
    with pytest.raises((ValueError, TypeError)):
        mapper.map(broken)


# --- Scraper ---


def test_scraper_full_pipeline(fixture_state) -> None:
    html = _srp_html(fixture_state)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html)

    scraper = AutoScout24Scraper(client=httpx.Client(transport=httpx.MockTransport(handler)))
    listings = scraper.run(["citroen/c4-cactus"], max_pages=1)

    assert len(listings) == 2
    first = next(l for l in listings if l.source_listing_id.startswith("17c65c53"))
    assert first.brand == "Citroen"
    assert first.price == 3890
    assert first.country == "ES"


def test_scraper_propagates_403() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403)

    scraper = AutoScout24Scraper(client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(RuntimeError, match="403"):
        scraper.run(["audi/a3"])


def test_scraper_page_marker_in_build_url() -> None:
    assert "page=2" in AutoScout24Scraper._build_url(2, "E", "audi/a3")
    assert "cy=E" in AutoScout24Scraper._build_url(1, "E", "audi/a3")


def test_hybrids_are_recognised_and_plug_ins_told_apart() -> None:
    from scrapers.autoscout24.mapper import _fuel

    assert _fuel("Electro/Gasolina", "BMW 520 i 48V") == "hybrid"
    assert _fuel("Electro/Gasolina", "Volkswagen Tiguan 1.4 TSI eHybrid") == "plug-in-hybrid"
    assert _fuel("Electro/Diésel", "Mercedes-Benz E 300 de") == "plug-in-hybrid"
    assert _fuel("Diésel", "BMW 530e") == "diesel"


def test_targeted_search_url() -> None:
    url = AutoScout24Scraper._build_url(1, "D", "volkswagen/golf")
    assert url.startswith("https://www.autoscout24.es/lst/volkswagen/golf?")
    assert "cy=D" in url
    assert "damaged_listing=exclude" in url


def test_deep_search_waits_between_pages_and_stops_at_the_last_one(fixture_state, monkeypatch) -> None:
    from scrapers.autoscout24 import scraper as module

    waits: list[float] = []
    monkeypatch.setattr(module.time, "sleep", waits.append)
    pages: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        pages.append(request.url.params["page"])
        state = fixture_state if len(pages) <= 3 else {"props": {"pageProps": {"listings": []}}}
        return httpx.Response(200, text=_srp_html(state))

    scraper = AutoScout24Scraper(client=httpx.Client(transport=httpx.MockTransport(handler)))
    listings = scraper.run(max_pages=40, country_codes=["E"], models=["audi/a3"])

    assert pages == ["1", "2", "3", "4"]
    assert waits == [5.0, 5.0, 5.0]
    assert len(listings) == 6


@pytest.mark.parametrize(
    ("version", "fuel"),
    [
        ("50 TFSI-E BTW-auto", "plug-in-hybrid"),
        ("xDrive30e M Sport", "plug-in-hybrid"),
        ("T6 Recharge Plus Dark", "plug-in-hybrid"),
        ("T8 Twin Engine AWD", "plug-in-hybrid"),
        ("40 TDI quattro Edition", "hybrid"),
        ("1.5 eTSI 150 CV DSG", "hybrid"),
        ("xDrive20d mhev", "hybrid"),
        ("B4 AWD", "hybrid"),
        (None, "hybrid"),
    ],
)
def test_plug_in_trade_names(version, fuel) -> None:
    from scrapers.base.fuel import refine_fuel

    assert refine_fuel("hybrid", version) == fuel
    assert refine_fuel("diesel", version) == "diesel"


def test_brand_page_gives_the_catalogue_of_the_portal() -> None:
    def links(*names: str) -> list[dict]:
        return [{"url": f"https://www.autoscout24.es/lst/{name}", "anchorText": name} for name in names]

    props = {
        "numberOfResults": 2489,
        "taxonomy": {
            "topMakes": [{"label": "Volkswagen"}],
            "makesSorted": [{"label": "Citroën"}, {"label": "Land Rover"}, {"label": "Volkswagen"}],
        },
        "interlinking": [
            {"id": "topModels", "links": links("land-rover/defender", "land-rover/freelander")},
            {"id": "bodyTypes", "links": links("land-rover/bt_cabrio")},
        ],
    }
    asked: list[httpx.URL] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.url)
        if "fantasma" in request.url.path:
            return httpx.Response(404)
        return httpx.Response(200, text=_srp_html({"props": {"pageProps": props}}))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    scraper = AutoScout24Scraper(client=client, country_delay=0)
    page = scraper.brand_page("land-rover")

    assert (page.total, page.brands) == (2489, ["volkswagen", "citroen", "land-rover"])
    assert page.models == ["land-rover/defender", "land-rover/freelander"]
    assert scraper.brand_page("fantasma") is None
    assert scraper.count("land-rover/defender", abroad=True) == 2489
    assert scraper.count("land-rover/fantasma", abroad=False) == 0
    assert asked[2].params["cy"] == "D,F,I,NL,B,A,L"
    # robots.txt prohíbe `/lst?`: siempre con la marca en la dirección.
    assert all(url.path.startswith("/lst/") and len(url.path) > 5 for url in asked)


def test_sparse_years_are_searched_apart(fixture_state, monkeypatch) -> None:
    from scrapers.autoscout24 import scraper as module

    monkeypatch.setattr(module.time, "sleep", lambda _: None)
    seen: list[tuple] = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        seen.append((request.url.path, params["page"], params.get("fregfrom"), params.get("fregto")))
        return httpx.Response(200, text=_srp_html(fixture_state))

    scraper = AutoScout24Scraper(client=httpx.Client(transport=httpx.MockTransport(handler)))
    scraper.run(models=["audi/a3", "audi/a4"], years={"audi/a3": [2012]})

    # La búsqueda del año trae menos de una página: no se pide la segunda.
    assert seen == [
        ("/lst/audi/a3", "1", None, None),
        ("/lst/audi/a3", "1", "2012", "2012"),
        ("/lst/audi/a4", "1", None, None),
    ]


def test_specs_come_from_the_portal_codes(mapper, fixture_state) -> None:
    record = fixture_state["props"]["pageProps"]["listings"][0]
    # Sin código de carrocería: "variant_id:,".
    assert mapper.map(record).specs == {"generation": 2136, "engine": 3705, "trim": 3639, "month": 10}
    assert mapper.map(_listing_record()).specs == {}


def test_brand_new_cars_have_this_year_and_no_mileage(mapper) -> None:
    record = _listing_record(vehicleDetails=[{"data": "73 kW (99 CV)", "ariaLabel": "Potencia"}])
    record["vehicle"] = {**record["vehicle"], "mileageInKm": None, "offerType": "N"}
    new = mapper.map(record)
    assert (new.year, new.mileage) == (new.scraped_at.year, 0)

    # Usado y sin año: no se inventa.
    record["vehicle"]["offerType"] = "U"
    used = mapper.map(record)
    assert (used.year, used.mileage) == (None, None)
