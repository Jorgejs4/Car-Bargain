"""El censo descubre los modelos en el portal y elige cuáles seguir, sin ninguna lista."""

import json
import time

import pytest
from scrapers.autoscout24.scraper import BrandPage
from workers import market_census


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, bytes] = {}
        self.hashes: dict[str, dict[bytes, bytes]] = {}

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value):
        self.values[key] = value.encode()

    def hgetall(self, key):
        return self.hashes.get(key, {})

    def hset(self, key, field=None, value=None, mapping=None):
        for name, content in (mapping or {field: value}).items():
            self.hashes.setdefault(key, {})[name.encode()] = str(content).encode()


class FakePortal:
    """Portal con marcas y modelos inventados: {marca: {modelo: (España, fuera)}}."""

    def __init__(self, market: dict[str, dict[str, tuple[int, int]]], *, missing: tuple = ()) -> None:
        self.market, self.missing, self.asked = market, missing, []

    def brand_page(self, brand):
        self.asked.append(brand)
        if brand in self.missing:
            return None
        models = self.market.get(brand, {})
        return BrandPage(
            total=sum(spain for spain, _ in models.values()),
            brands=[*self.market, *self.missing],
            models=[f"{brand}/{m}" for m in sorted(models, key=lambda m: -models[m][0])],
        )

    def count(self, model, *, abroad):
        self.asked.append((model, abroad))
        brand, name = model.split("/")
        return self.market[brand][name][abroad]


_MARKET = {
    "volkswagen": {"a": (900, 5000), "b": (500, 100)},
    "nueva": {"x": (700, 3000), **{f"raro{i}": (10 - i, 50) for i in range(8)}},
    "pequena": {"y": (30, 9000)},
}


def test_census_finds_brands_and_models_by_itself() -> None:
    client, portal = FakeRedis(), FakePortal(_MARKET, missing=("fantasma",))
    market_census.advance(client, portal, requests=100, min_spain=400)

    census = market_census.load(client)
    assert (census["nueva/x"]["spain"], census["nueva/x"]["abroad"]) == (700, 3000)
    # Vienen por popularidad: tras tres seguidos con pocos coches no se pregunta por más.
    assert "nueva/raro2" in census and "nueva/raro3" not in census
    # Una marca con pocos coches en total no se mira por dentro, y una sin página no lo para.
    assert "pequena" in census and "pequena/y" not in census
    assert "fantasma" in census

    portal.asked.clear()
    assert market_census.advance(client, portal, requests=100, min_spain=400) == 0
    assert portal.asked == []


def test_census_continues_where_it_stopped() -> None:
    client = FakeRedis()
    turns = []
    for _ in range(12):
        portal = FakePortal(_MARKET)
        turns.append(market_census.advance(client, portal, requests=4, min_spain=400))
        # Un modelo de más de 400 cuesta dos consultas: puede pasarse por una.
        assert turns[-1] <= 5
    whole = FakeRedis()
    market_census.advance(whole, FakePortal(_MARKET), requests=100, min_spain=400)
    assert market_census.load(client).keys() == market_census.load(whole).keys()
    assert turns[-1] == 0


def test_old_counts_are_asked_again(monkeypatch) -> None:
    client = FakeRedis()
    market_census.advance(client, FakePortal(_MARKET), requests=100, min_spain=400)
    grown = {**_MARKET, "volkswagen": {**_MARKET["volkswagen"], "recien": (1200, 4000)}}
    now = time.time()
    monkeypatch.setattr(market_census.time, "time", lambda: now + 31 * 86_400)
    market_census.advance(client, FakePortal(grown), requests=100, min_spain=400)
    assert market_census.load(client)["volkswagen/recien"]["spain"] == 1200


def _entry(spain: int, abroad: int) -> dict:
    return {"at": 0, "spain": spain, "abroad": abroad}


def _choose(census, results=None, **kwargs):
    return market_census.choose(
        census, results or {}, lambda m: tuple(m.split("/")), **({"size": 2, "min_spain": 400} | kwargs)
    )


def test_models_are_chosen_by_supply_and_by_their_results() -> None:
    census = {
        "m": _entry(9000, 0),
        "m/mucho": _entry(500, 6000),
        "m/medio": _entry(500, 4000),
        "m/poco": _entry(500, 1000),
        "m/sin-venta": _entry(100, 50_000),
    }
    # Sin España no se sabe por cuánto se vende, por mucho que haya fuera.
    assert _choose(census) == ["m/mucho", "m/medio"]
    # Muchos coches vistos y ninguna oportunidad: deja su sitio.
    results = {("m", "mucho"): (0, 2000), ("m", "medio"): (60, 1000), ("m", "poco"): (40, 1000)}
    assert _choose(census, results) == ["m/medio", "m/poco"]


@pytest.mark.parametrize(("abroad", "expected"), [(4400, "m/viejo"), (6000, "m/nuevo")])
def test_a_followed_model_only_leaves_for_a_clearly_better_one(abroad: int, expected: str) -> None:
    census = {"m/viejo": _entry(500, 4000), "m/nuevo": _entry(500, abroad)}
    assert _choose(census, size=1, following=["m/viejo"]) == [expected]


def test_followed_models_need_no_list(monkeypatch) -> None:
    """Primero los del censo; mientras no llega para todos, los que más coches tienen."""
    from datetime import datetime, timezone

    from app.db.session import SessionLocal
    from app.services.ingest import ingest_listings
    from scrapers.base.models import NormalizedListing
    from workers import tasks

    client = FakeRedis()
    entries = {"volkswagen/id-3": _entry(800, 5000), "land-rover/defender": _entry(90, 0)}
    client.hset("market:census", mapping={k: json.dumps(v) for k, v in entries.items()})
    monkeypatch.setattr(tasks, "_redis", lambda: client)
    monkeypatch.setattr(tasks.settings, "scraper_followed_models", 2)
    ads = [("Volkswagen", "ID.3", 1), ("Land Rover", "Defender", 4), ("Citroën", "C-Elysée", 3), ("Seat", "Ibiza", 2)]
    listings = [
        NormalizedListing(
            source="autoscout24", source_listing_id=f"{model}{i}", url="https://x/1",
            title=model, brand=brand, model=model, year=2020, mileage=50_000 + 777 * i,
            price=15_000, country="ES", scraped_at=datetime.now(timezone.utc),
        )
        for brand, model, n in ads
        for i in range(n)
    ]
    with SessionLocal() as db:
        ingest_listings(db, listings)
        followed = tasks.followed_models(db)
        db.rollback()
    # El Defender ya se contó y no llega a 400 en España.
    assert followed == ["volkswagen/id-3", "citroen/c-elysee"]
