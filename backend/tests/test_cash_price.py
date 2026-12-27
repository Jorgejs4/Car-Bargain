"""Precio al contado: del texto del vendedor al anuncio guardado."""

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from app.db.session import engine
from app.main import app
from app.models import (
    Listing,
    ListingEvent,
    ListingEventType,
    ListingSnapshot,
    ListingStatus,
)
from app.services.cash_price import cash_price
from app.services.ingest import ingest_listings
from fastapi.testclient import TestClient
from scrapers.base.models import NormalizedListing
from sqlalchemy import select
from sqlalchemy.orm import Session


@pytest.mark.parametrize(
    ("text", "listed", "expected"),
    [
        ("Precio al contado: 36990 euros\nCondiciones de la financiación", 33627, 36990),
        ("Equipamiento\nPRECIO DE CONTADO: 30.499 €\nPRECIO FINANCIADO: 27.449 €", 27449, 30499),
        ("precio contado 11 990€", 10990, 11990),
        ("Precio al contado: 11.990€", 11990, None),  # ya es el publicado
        ("PRECIO AL CONTADO: 40.000€", 41900, None),
        ("Precio al contado: 900000 euros", 9000, None),  # no puede ser
        ("Precio contado. Financiación a su medida. 12 meses", 37999, None),
        ("Gastos de 36990 euros", 33627, None),
        (None, 33627, None),
    ],
)
def test_cash_price(text, listed, expected) -> None:
    assert cash_price(text, listed) == expected


def _ad(price: float) -> NormalizedListing:
    return NormalizedListing(
        source="autoscout24", source_listing_id="cash-1", url="https://example.test/cash-1",
        brand="BMW", model="X3", year=2023, mileage=69596, fuel="diesel", price=price,
        country="ES", title="BMW X3", scraped_at=datetime.now(timezone.utc),
    )


def _state(listing_id: int):
    with Session(engine) as db:
        listing = db.get(Listing, listing_id)
        latest = db.scalar(
            select(ListingSnapshot).where(ListingSnapshot.listing_id == listing_id)
            .order_by(ListingSnapshot.id.desc()).limit(1)
        )
        changes = db.scalars(
            select(ListingEvent).where(
                ListingEvent.listing_id == listing_id,
                ListingEvent.event_type == ListingEventType.PRICE_CHANGED,
            ).order_by(ListingEvent.id)
        ).all()
        return listing, latest, [
            (Decimal(e.old_value["price"]), Decimal(e.new_value["price"])) for e in changes
        ]


def test_the_cash_price_replaces_the_financed_one_without_fake_changes(
    committed_session, monkeypatch
) -> None:
    from workers import tasks

    detail = {"description": "Precio al contado: 36990 euros\nCoche nacional.", "seller_type": "private"}
    monkeypatch.setattr(tasks, "fetch_listing_detail", lambda source, url: detail)

    def _see(ad):
        with Session(engine) as db:
            listing_id = ingest_listings(db, [ad]).affected_listing_ids[0]
            db.commit()
            return listing_id

    listing_id = _see(_ad(33627))
    tasks.enrich_listing_text(listing_id)
    listing, latest, changes = _state(listing_id)
    assert (latest.price, latest.raw_data["financed_price"]) == (36990, 33627)
    assert (listing.initial_price, listing.seller_type, changes) == (36990, "private", [])

    # Verlo otra vez igual no cambia nada ni pide la ficha.
    _see(_ad(33627))
    assert _state(listing_id)[1].id == latest.id
    with Session(engine) as db:
        assert tasks.pending_text_ids(db, 10) == ([], [])

    # Baja el publicado: el de contado se vuelve a leer antes de darlo por cambiado.
    _see(_ad(32627))
    assert _state(listing_id)[2] == []
    with Session(engine) as db:
        assert tasks.pending_text_ids(db, 10) == ([], [listing_id])
    detail["description"] = "Precio al contado: 35990 euros\nCoche nacional."
    tasks.enrich_listing_text(listing_id)
    listing, latest, changes = _state(listing_id)
    assert (latest.price, latest.raw_data["financed_price"]) == (35990, 32627)
    assert changes == [(36990, 35990)]

    shown = TestClient(app).get(f"/api/v1/listings/{listing_id}").json()
    assert (shown["price"], shown["financed_price"], shown["price_drop"]) == (35990, 32627, 1000)
    assert [s["price"] for s in shown["snapshots"]] == [36990, 36990, 36990, 35990]


def test_an_ad_the_site_deleted_is_no_longer_offered(committed_session, monkeypatch) -> None:
    import httpx
    from workers import tasks

    def _gone(source, url):
        request = httpx.Request("GET", url)
        raise httpx.HTTPStatusError("gone", request=request, response=httpx.Response(410, request=request))

    with Session(engine) as db:
        listing_id = ingest_listings(db, [_ad(20000)]).affected_listing_ids[0]
        db.commit()
    monkeypatch.setattr(tasks, "fetch_listing_detail", _gone)
    assert tasks.enrich_listing_batch([listing_id]) == {"listings": 1, "failed": 0}
    assert _state(listing_id)[0].status == ListingStatus.STALE

    # Si vuelve a salir en las búsquedas, se ofrece y se lee otra vez.
    with Session(engine) as db:
        ingest_listings(db, [_ad(20000)])
        db.commit()
        assert tasks.pending_text_ids(db, 10) == ([], [listing_id])
    assert _state(listing_id)[0].status == ListingStatus.ACTIVE


def test_pending_details_are_spaced_for_coches_net_and_grouped_for_the_rest(monkeypatch) -> None:
    from workers import tasks

    single, batches = [], []
    monkeypatch.setattr(tasks, "pending_text_ids", lambda db, limit: ([1, 2, 3], list(range(10, 130))))
    monkeypatch.setattr(
        tasks.enrich_listing_text, "apply_async", lambda args, **kw: single.append((args[0], kw["countdown"]))
    )
    monkeypatch.setattr(tasks.enrich_listing_batch, "apply_async", lambda args, **kw: batches.append(args[0]))

    assert tasks.enrich_pending_text() == {"queued": 123}
    assert single == [(1, 0), (2, 60), (3, 120)]
    assert [len(batch) for batch in batches] == [50, 50, 20]


def test_one_bad_ad_does_not_stop_the_batch_but_a_block_does(monkeypatch) -> None:
    from workers import tasks

    read = []

    def _read(listing_id):
        read.append(listing_id)
        if listing_id == 1:
            raise RuntimeError("raro")
        return {"status": "blocked" if listing_id == 3 else "done"}

    monkeypatch.setattr(tasks, "_read_detail", _read)
    assert tasks.enrich_listing_batch([1, 2, 3, 4])["failed"] == 1
    assert read == [1, 2, 3]
