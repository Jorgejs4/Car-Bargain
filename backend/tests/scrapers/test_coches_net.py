import json
from pathlib import Path

import httpx
import pytest
from scrapers.coches_net.mapper import CochesNetMapper
from scrapers.coches_net.models import commercial_model
from scrapers.coches_net.parser import CochesNetParser, ParseError
from scrapers.coches_net.scraper import CochesNetScraper

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "coches_net" / "srp.json"
FIXTURE_BLOCKED = Path(__file__).resolve().parents[1] / "fixtures" / "coches_net" / "blocked.html"


@pytest.fixture()
def fixture_state() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture()
def parser() -> CochesNetParser:
    return CochesNetParser()


@pytest.fixture()
def mapper() -> CochesNetMapper:
    return CochesNetMapper()


def _srp_html_from_state(state: dict) -> str:
    """Reconstruye el HTML real: el estado, con un bloque por ruta, como string JS."""
    payload = json.dumps(json.dumps({"loaderData": {"root": None, "0-1": state}}))
    return f"<script>window.__staticRouterHydrationData = JSON.parse({payload});</script>"


def _listing_record(**overrides) -> dict:
    record = {
        "id": "71090895",
        "make": "DS",
        "model": "DS 7 Crossback",
        "title": "DS DS 7 Crossback 1.6 E-Tense 300 Louvre auto 4WD 5p eléctrico híbrido 2021",
        "price": 24995,
        "km": 61178,
        "year": 2021,
        "hp": 300,
        "fuelType": "Híbrido enchufable",
        "url": "/ds-ds-7-crossback-16-etense-300-louvre-auto-4wd-5p-electrico-hibrido-2021-en-barcelona-71090895-covo.aspx",
        "isProfessional": True,
        "location": {
            "mainProvince": "Barcelona",
            "cityLiteral": "Barcelona Capital",
            "regionLiteral": "Catalunya",
        },
        "photos": [
            "https://a.ccdn.es/cnet/vehicles/20437878/2fed1f69-2f94-4740-a2de-4f3884a37939.jpg",
            "https://a.ccdn.es/cnet/vehicles/20437878/4f7963e2-73bd-4daf-972b-18f1cffd546d.jpg",
        ],
    }
    record.update(overrides)
    return record


# --- Parser ---


def test_parser_extracts_from_real_fixture(parser, fixture_state) -> None:
    records = parser.parse(fixture_state)
    assert len(records) == 2
    assert records[0]["id"] == "71090895"
    assert records[0]["make"] == "DS"
    assert records[0]["price"] == 24995


def test_parser_extracts_from_html(parser, fixture_state) -> None:
    records = parser.parse(_srp_html_from_state(fixture_state))
    assert len(records) == 2


def test_parser_accepts_empty_results(parser) -> None:
    assert parser.parse({"initialResults": {}}) == []
    assert parser.parse({}) == []


def test_parser_raises_on_blocked_page(parser) -> None:
    blocked = FIXTURE_BLOCKED.read_text(encoding="utf-8")
    with pytest.raises(ParseError, match="bloqueo"):
        parser.parse(blocked)


def test_parser_raises_on_unrecognized_html(parser) -> None:
    with pytest.raises(ParseError):
        parser.parse("<html><body>Hola</body></html>")


# --- Mapper ---


def test_mapper_maps_used_car(mapper) -> None:
    listing = mapper.map(_listing_record())
    assert listing.source == "coches_net"
    assert listing.source_listing_id == "71090895"
    assert listing.brand == "DS"
    assert listing.model == "DS 7 Crossback"
    assert listing.year == 2021
    assert listing.mileage == 61178
    assert listing.power_kw == pytest.approx(220.7, abs=0.1)
    assert listing.fuel == "plug-in-hybrid"
    assert listing.transmission is None
    assert listing.price == 24995
    assert listing.seller_type == "dealer"
    assert listing.country == "ES"
    assert listing.city == "Barcelona Capital"
    assert listing.title.startswith("DS DS 7 Crossback")
    assert len(listing.image_urls) == 2


def test_mapper_private_seller(mapper) -> None:
    listing = mapper.map(_listing_record(isProfessional=False))
    assert listing.seller_type == "private"


def test_mapper_gasoline_fuel(mapper) -> None:
    listing = mapper.map(_listing_record(fuelType="Gasolina", hp=90))
    assert listing.fuel == "petrol"
    assert listing.power_kw == pytest.approx(66.2, abs=0.1)


def test_mapper_unknown_values_to_none(mapper) -> None:
    listing = mapper.map(
        _listing_record(fuelType="Antimateria", year=None, km=None, hp=None)
    )
    assert listing.fuel is None
    assert listing.year is None
    assert listing.mileage is None
    assert listing.power_kw is None


@pytest.mark.parametrize(
    "broken",
    [
        _listing_record(price=None),
        _listing_record(id=None),
        _listing_record(make=None),
        _listing_record(model=None),
    ],
    ids=["sin-precio", "sin-id", "sin-marca", "sin-modelo"],
)
def test_mapper_rejects_invalid_records(mapper, broken) -> None:
    with pytest.raises((ValueError, TypeError)):
        mapper.map(broken)


# --- Scraper ---


def test_scraper_full_pipeline(fixture_state) -> None:
    html = _srp_html_from_state(fixture_state)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html)

    scraper = CochesNetScraper(client=httpx.Client(transport=httpx.MockTransport(handler)))
    listings = scraper.run("ds", lambda _: None)

    assert len(listings) == 2
    first = next(l for l in listings if l.source_listing_id == "71090895")
    assert first.brand == "DS"
    assert first.price == 24995
    assert first.country == "ES"


def test_scraper_raises_on_blocked_page() -> None:
    blocked = FIXTURE_BLOCKED.read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=blocked)

    scraper = CochesNetScraper(client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(RuntimeError, match="anti-bot"):
        scraper.run("ds", lambda _: None)


def test_scraper_propagates_403() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403)

    scraper = CochesNetScraper(client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(RuntimeError, match="403"):
        scraper.run("ds", lambda _: None)


def test_scraper_build_url_pagination() -> None:
    assert CochesNetScraper._build_url(1, "bmw") == "https://www.coches.net/bmw/segunda-mano/"
    assert (
        CochesNetScraper._build_url(2, "bmw/serie_3")
        == "https://www.coches.net/bmw/serie_3/segunda-mano/?pg=2"
    )


def _page(first_id: int, model: str = "A4", size: int = 35) -> str:
    items = [_listing_record(id=str(first_id + i), make="Audi", model=model) for i in range(size)]
    links = "".join(f'<a href="/audi/{name}/segunda-mano/">' for name in ("a4", "a3", "diesel"))
    return links + _srp_html_from_state({"initialResults": {"items": items}})


def _scraper_with(pages) -> tuple[CochesNetScraper, list[str]]:
    """Scraper que recibe `pages` en orden; devuelve también las direcciones pedidas."""
    urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        page = pages[len(urls) - 1]
        return page if isinstance(page, httpx.Response) else httpx.Response(200, text=page)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return CochesNetScraper(client=client, delay=0), urls


def _first(families):
    return next(iter(families))[0]


def test_scraper_takes_the_families_from_the_page_of_the_brand() -> None:
    scraper, urls = _scraper_with([_page(0), _page(100), _page(200, size=3)])
    offered = []

    def choose(families):
        offered.extend(families.items())
        return _first(families)

    listings = scraper.run("audi", choose, max_pages=5)
    assert offered == [(("audi/a4", "A4"), 35)]
    assert len(listings) == 73
    # La segunda página de la familia viene a medias: es la última.
    assert [url.removeprefix("https://www.coches.net/") for url in urls] == [
        "audi/segunda-mano/",
        "audi/a4/segunda-mano/",
        "audi/a4/segunda-mano/?pg=2",
    ]


def test_scraper_survives_a_brand_or_family_that_does_not_exist() -> None:
    scraper, _ = _scraper_with([httpx.Response(404)])
    assert scraper.run("ds_automobiles", _first, max_pages=4) == []
    scraper, urls = _scraper_with([_page(0), httpx.Response(404)])
    assert len(scraper.run("audi", _first, max_pages=4)) == 35
    assert len(urls) == 2


def test_scraper_reads_only_the_brand_when_no_family_is_chosen() -> None:
    scraper, urls = _scraper_with([_page(0)])
    assert len(scraper.run("audi", lambda _: None, max_pages=4)) == 35
    assert len(urls) == 1


def test_scraper_never_asks_for_pages_that_robots_forbids() -> None:
    scraper, urls = _scraper_with([_page(i * 100) for i in range(12)])
    scraper.run("audi", _first, max_pages=12)
    assert len(urls) == 7  # la marca y seis de la familia


def test_scraper_stops_at_the_first_block_and_keeps_what_it_read() -> None:
    blocked = FIXTURE_BLOCKED.read_text(encoding="utf-8")
    scraper, urls = _scraper_with([_page(0), blocked])
    assert len(scraper.run("audi", _first, max_pages=4)) == 35
    assert len(urls) == 2


def test_publication_date_is_when_the_ad_was_created(mapper) -> None:
    listing = mapper.map(
        _listing_record(creationDate="2026-11-02T10:00:00Z", publicationDate="2026-12-26T10:00:00Z")
    )
    assert listing.published_at.date().isoformat() == "2026-11-02"


@pytest.mark.parametrize(
    ("brand", "family", "version", "expected"),
    [
        ("BMW", "Serie 3", "320d xDrive Touring", "320"),
        ("BMW", "Serie 3", "M3 Comp. Touring", "M3"),
        ("BMW", "Serie 1", "M135i xDrive", "135"),
        ("BMW", "X3", "xDrive20d", "X3"),
        ("MERCEDES-BENZ", "Clase C", "C 220 d Estate", "C 220"),
        ("MERCEDES-BENZ", "Clase C", "C Coupe 250 d", "C 250"),
        ("MERCEDES-BENZ", "Clase C", "MercedesAMG C 43 4MATIC Estate", "C 43 AMG"),
        ("MERCEDES-BENZ", "Clase A", "A 200 AMG Line", "A 200"),
        ("MERCEDES-BENZ", "Clase M", "ML 350 BlueTEC", "ML 350"),
        ("MINI", "MINI", "COOPER S CABRIO", "Cooper S Cabrio"),
        ("MINI", "COUNTRYMAN", "Cooper D", "Cooper D Countryman"),
        ("VOLKSWAGEN", "Golf", "GTI 2.0 TSI", "Golf GTI"),
        ("VOLKSWAGEN", "Tiguan", "Advance 2.0 TDI", "Tiguan"),
        ("AUDI", "A4", "40 TDI S line", "A4"),
        # Sin versión en el título se deja la familia: no se adivina.
        ("BMW", "Serie 3", "", "Serie 3"),
    ],
)
def test_models_are_named_like_in_the_other_portal(brand, family, version, expected) -> None:
    assert commercial_model(brand, family, f"{brand} {family} {version}") == expected
