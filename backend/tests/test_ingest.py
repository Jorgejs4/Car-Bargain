from datetime import datetime, timedelta, timezone

from app.models import (
    Listing,
    ListingEvent,
    ListingEventType,
    ListingSnapshot,
    ListingStatus,
    Vehicle,
)
from app.services.ingest import ingest_listings
from scrapers.base.models import NormalizedListing
from sqlalchemy import func, select


def _make_nl(**overrides) -> NormalizedListing:
    data = {
        "source": "mobile_de",
        "source_listing_id": "1001",
        "url": "https://suchen.mobile.de/fahrzeuge/details.html?id=1001&vc=Car",
        "brand": "Volkswagen",
        "model": "Golf",
        "year": 2013,
        "mileage": 100000,
        "fuel": "petrol",
        "transmission": "manual",
        "power_kw": 100.0,
        "price": 12000.0,
        "currency": "EUR",
        "seller_type": "dealer",
        "country": "DE",
        "city": "Berlin",
        "title": "VW Golf GTI",
        "scraped_at": datetime.now(timezone.utc),
    }
    data.update(overrides)
    return NormalizedListing(**data)


def _count(session, model) -> int:
    return session.scalar(select(func.count()).select_from(model))


def test_ingest_creates_listing_vehicle_snapshot_and_listed_event(db_session) -> None:
    nl = _make_nl()
    result = ingest_listings(db_session, [nl])
    db_session.commit()

    assert result.listings_created == 1
    assert result.snapshots_appended == 1
    assert result.events_emitted == 1
    assert result.skipped == 0

    listing = db_session.scalar(select(Listing).where(Listing.source == "mobile_de"))
    assert listing is not None
    assert listing.source_listing_id == "1001"
    assert listing.status == ListingStatus.ACTIVE
    assert listing.first_seen_at == nl.scraped_at
    assert listing.vehicle_id is not None

    vehicle = db_session.get(Vehicle, listing.vehicle_id)
    assert vehicle.brand == "Volkswagen"
    assert vehicle.model == "Golf"

    snapshot = db_session.scalar(select(ListingSnapshot))
    assert snapshot.price == nl.price
    # Solo lo que no está ya en columnas; las fotos, porque es la primera vez.
    assert snapshot.raw_data == {
        "brand": "Volkswagen", "model": "Golf", "year": 2013, "fuel": "petrol",
        "transmission": "manual", "power_kw": 100.0, "image_urls": [],
    }

    event = db_session.scalar(select(ListingEvent))
    assert event.event_type == ListingEventType.LISTED


def test_ingest_is_idempotent_and_snapshots_are_append_only(db_session) -> None:
    first = _make_nl(scraped_at=datetime(2026, 8, 1, tzinfo=timezone.utc), price=12000.0)
    second = _make_nl(scraped_at=datetime(2026, 8, 2, tzinfo=timezone.utc), price=11500.0)

    ingest_listings(db_session, [first])
    result = ingest_listings(db_session, [second])
    db_session.commit()

    assert result.listings_created == 0
    assert result.listings_updated == 1
    assert _count(db_session, Listing) == 1
    assert _count(db_session, Vehicle) == 1
    assert _count(db_session, ListingSnapshot) == 2

    snapshots = db_session.scalars(select(ListingSnapshot).order_by(ListingSnapshot.scraped_at)).all()
    assert {float(s.price) for s in snapshots} == {12000.0, 11500.0}

    events = db_session.scalars(select(ListingEvent)).all()
    assert [e.event_type for e in events] == [ListingEventType.LISTED, ListingEventType.PRICE_CHANGED]


def test_ingest_without_price_change_emits_no_price_event(db_session) -> None:
    first = _make_nl(scraped_at=datetime(2026, 8, 1, tzinfo=timezone.utc), price=12000.0)
    second = _make_nl(scraped_at=datetime(2026, 8, 2, tzinfo=timezone.utc), price=12000.0)
    ingest_listings(db_session, [first])
    ingest_listings(db_session, [second])
    db_session.commit()
    assert _count(db_session, ListingEvent) == 1


def test_ingest_emits_mileage_change_event(db_session) -> None:
    first = _make_nl(scraped_at=datetime(2026, 8, 1, tzinfo=timezone.utc), mileage=100000)
    second = _make_nl(scraped_at=datetime(2026, 8, 2, tzinfo=timezone.utc), mileage=101000)
    ingest_listings(db_session, [first])
    ingest_listings(db_session, [second])
    db_session.commit()

    types = db_session.scalars(select(ListingEvent.event_type)).all()
    assert ListingEventType.MILEAGE_CHANGED in types


def test_reappeared_removed_listing_is_reactivated(db_session) -> None:
    removed = Listing(
        source="mobile_de",
        source_listing_id="1001",
        first_seen_at=datetime.now(timezone.utc),
        status=ListingStatus.REMOVED,
    )
    db_session.add(removed)
    db_session.commit()

    result = ingest_listings(db_session, [_make_nl()])
    db_session.commit()

    listing = db_session.scalar(select(Listing).where(Listing.source == "mobile_de"))
    assert listing.status == ListingStatus.ACTIVE
    assert result.listings_updated == 1

    event = db_session.scalar(select(ListingEvent).order_by(ListingEvent.id.desc()))
    assert event.event_type == ListingEventType.REAPPEARED


def test_stale_listing_is_reactivated_with_status_changed_event(db_session) -> None:
    stale = Listing(
        source="mobile_de",
        source_listing_id="1001",
        first_seen_at=datetime.now(timezone.utc),
        status=ListingStatus.STALE,
    )
    db_session.add(stale)
    db_session.commit()

    result = ingest_listings(db_session, [_make_nl()])
    db_session.commit()

    listing = db_session.scalar(select(Listing).where(Listing.source == "mobile_de"))
    assert listing.status == ListingStatus.ACTIVE
    assert result.listings_updated == 1

    event = db_session.scalar(select(ListingEvent).order_by(ListingEvent.id.desc()))
    assert event.event_type == ListingEventType.STATUS_CHANGED
    assert event.old_value == {"status": "STALE"}
    assert event.new_value == {"status": "ACTIVE"}


def test_sold_listing_is_not_reactivated_by_reappearance(db_session) -> None:
    sold = Listing(
        source="mobile_de",
        source_listing_id="1001",
        first_seen_at=datetime.now(timezone.utc),
        status=ListingStatus.SOLD,
    )
    db_session.add(sold)
    db_session.commit()

    ingest_listings(db_session, [_make_nl()])
    db_session.commit()

    listing = db_session.scalar(select(Listing).where(Listing.source == "mobile_de"))
    assert listing.status == ListingStatus.SOLD


def test_vehicle_shared_by_same_key_and_distinct_by_power(db_session) -> None:
    a = _make_nl(source_listing_id="1", power_kw=100.0)
    b = _make_nl(source_listing_id="2", power_kw=100.0)
    c = _make_nl(source_listing_id="3", power_kw=150.0)

    ingest_listings(db_session, [a, b, c])
    db_session.commit()

    assert _count(db_session, Vehicle) == 2

    id_a = db_session.scalar(select(Listing.vehicle_id).where(Listing.source_listing_id == "1"))
    id_b = db_session.scalar(select(Listing.vehicle_id).where(Listing.source_listing_id == "2"))
    id_c = db_session.scalar(select(Listing.vehicle_id).where(Listing.source_listing_id == "3"))
    assert id_a == id_b
    assert id_c != id_a


def test_ingest_skips_only_the_bad_listing(db_session) -> None:
    good_1 = _make_nl(source_listing_id="1", scraped_at=datetime.now(timezone.utc))
    bad = _make_nl(source_listing_id="2", brand="V" * 200, scraped_at=datetime.now(timezone.utc))
    good_2 = _make_nl(source_listing_id="3", scraped_at=datetime.now(timezone.utc) + timedelta(minutes=1))

    result = ingest_listings(db_session, [good_1, bad, good_2])
    db_session.commit()

    assert result.skipped == 1
    assert result.listings_created == 2
    assert _count(db_session, Listing) == 2
    assert _count(db_session, ListingSnapshot) == 2


def test_text_signals_come_from_the_ad(db_session) -> None:
    nl = _make_nl(description="Unfallwagen, Motorschaden, Rost am Heck, Kratzer")
    ingest_listings(db_session, [nl])
    db_session.commit()

    signals = db_session.scalar(select(Listing)).text_signals
    assert signals is not None
    assert signals["has_accident"] is True
    assert signals["has_engine_issue"] is True
    assert signals["has_rust"] is True
    assert signals["has_cosmetic_damage"] is True
    assert signals["source"] == "listing_text"
    assert signals["confidence"] > 0
    assert "Unfallwagen" in signals["keywords_found"]


def test_text_signals_unknown_when_no_evidence(db_session) -> None:
    nl = _make_nl(title="VW Golf GTI", description="TÜV neu, Sommerreifen, Klima")
    ingest_listings(db_session, [nl])
    db_session.commit()

    signals = db_session.scalar(select(Listing)).text_signals
    assert signals["accident_free"] is False
    assert signals["has_accident"] is False
    assert signals["text_contradiction"] is False


def test_ingest_emits_description_changed_event(db_session) -> None:
    first = _make_nl(scraped_at=datetime(2026, 8, 1, tzinfo=timezone.utc), description="Primera versión")
    second = _make_nl(
        scraped_at=datetime(2026, 8, 2, tzinfo=timezone.utc), description="Versión editada por el vendedor"
    )
    ingest_listings(db_session, [first])
    result = ingest_listings(db_session, [second])
    db_session.commit()

    types = db_session.scalars(select(ListingEvent.event_type)).all()
    assert types == [ListingEventType.LISTED, ListingEventType.DESCRIPTION_CHANGED]
    assert result.events_emitted == 1


def test_no_description_changed_event_when_unchanged(db_session) -> None:
    first = _make_nl(scraped_at=datetime(2026, 8, 1, tzinfo=timezone.utc), title="Título fijo")
    second = _make_nl(scraped_at=datetime(2026, 8, 2, tzinfo=timezone.utc), title="Título fijo")
    ingest_listings(db_session, [first])
    ingest_listings(db_session, [second])
    db_session.commit()
    assert _count(db_session, ListingEvent) == 1


def test_ingest_collects_affected_listing_ids(db_session) -> None:
    a = _make_nl(source_listing_id="1", scraped_at=datetime.now(timezone.utc))
    b = _make_nl(source_listing_id="2", scraped_at=datetime.now(timezone.utc))
    result = ingest_listings(db_session, [a, b])
    db_session.commit()

    assert len(result.affected_listing_ids) == 2
    assert len(set(result.affected_listing_ids)) == 2


def test_ingest_changed_listing_ids_new_listings(db_session) -> None:
    result = ingest_listings(db_session, [_make_nl()])
    db_session.commit()
    assert len(result.changed_listing_ids) == 1


def test_ingest_changed_listing_ids_empty_when_identical(db_session) -> None:
    first = _make_nl(
        source_listing_id="1", scraped_at=datetime(2026, 8, 1, tzinfo=timezone.utc),
        image_urls=["https://img.example/1.jpg"],
    )
    second = _make_nl(
        source_listing_id="1", scraped_at=datetime(2026, 8, 2, tzinfo=timezone.utc),
        image_urls=["https://img.example/1.jpg"],
    )
    ingest_listings(db_session, [first])
    result = ingest_listings(db_session, [second])
    db_session.commit()
    assert len(result.affected_listing_ids) == 1
    assert result.changed_listing_ids == []


def test_ingest_changed_listing_ids_on_image_change(db_session) -> None:
    first = _make_nl(
        source_listing_id="1", scraped_at=datetime(2026, 8, 1, tzinfo=timezone.utc),
        image_urls=["https://img.example/1.jpg"],
    )
    second = _make_nl(
        source_listing_id="1", scraped_at=datetime(2026, 8, 2, tzinfo=timezone.utc),
        image_urls=["https://img.example/1.jpg", "https://img.example/2.jpg"],
    )
    ingest_listings(db_session, [first])
    result = ingest_listings(db_session, [second])
    db_session.commit()
    assert len(result.changed_listing_ids) == 1


def test_ingest_changed_listing_ids_on_stale_reactivation(db_session) -> None:
    stale = Listing(
        source="mobile_de",
        source_listing_id="1001",
        first_seen_at=datetime.now(timezone.utc),
        status=ListingStatus.STALE,
    )
    db_session.add(stale)
    db_session.commit()

    result = ingest_listings(db_session, [_make_nl()])
    db_session.commit()
    assert len(result.changed_listing_ids) == 1


def test_repeated_sighting_does_not_add_a_snapshot(db_session) -> None:
    first = _make_nl()
    ingest_listings(db_session, [first])
    result = ingest_listings(
        db_session, [_make_nl(scraped_at=first.scraped_at + timedelta(hours=6))]
    )

    assert result.snapshots_appended == 0
    assert _count(db_session, ListingSnapshot) == 1
    listing = db_session.scalar(select(Listing))
    assert listing.last_seen_at == first.scraped_at + timedelta(hours=6)

    changed = ingest_listings(
        db_session, [_make_nl(price=11500.0, scraped_at=first.scraped_at + timedelta(hours=12))]
    )
    assert changed.snapshots_appended == 1


def test_search_page_does_not_erase_the_seller_text(db_session) -> None:
    first = _make_nl()
    ingest_listings(db_session, [first])
    listing = db_session.scalar(select(Listing))
    listing.text_signals = {"detail_fetched": True, "has_problem": True, "deal_eligible": False}
    db_session.add(
        ListingSnapshot(
            listing_id=listing.id,
            scraped_at=first.scraped_at + timedelta(minutes=5),
            price=12000,
            currency="EUR",
            mileage=100000,
            title=first.title,
            description="Motor averiado, se vende tal cual.",
        )
    )
    db_session.flush()

    ingest_listings(
        db_session, [_make_nl(price=11000.0, scraped_at=first.scraped_at + timedelta(hours=6))]
    )

    latest = db_session.scalar(select(ListingSnapshot).order_by(ListingSnapshot.scraped_at.desc()))
    assert latest.price == 11000
    assert latest.description == "Motor averiado, se vende tal cual."
    assert db_session.scalar(select(Listing)).text_signals["has_problem"] is True


def test_vehicles_are_read_once_per_brand(db_session) -> None:
    from app.services.vehicle_matching import VehicleCandidates

    ingest_listings(db_session, [_make_nl()])
    queries: list[str] = []

    from sqlalchemy import event

    def _record(conn, cursor, statement, *args) -> None:
        if statement.lstrip().startswith("SELECT") and "FROM vehicles" in statement:
            queries.append(statement)

    connection = db_session.connection()
    event.listen(connection, "before_cursor_execute", _record)
    try:
        candidates = VehicleCandidates(db_session)
        for _ in range(20):
            candidates.for_brand("Volkswagen")
    finally:
        event.remove(connection, "before_cursor_execute", _record)
    assert len(queries) == 1


def _statements(session, listings) -> int:
    """Ingesta `listings` y devuelve cuántas sentencias SQL se han enviado."""
    from sqlalchemy import event

    statements: list[str] = []

    def _record(conn, cursor, statement, *args) -> None:
        statements.append(statement)

    connection = session.connection()
    event.listen(connection, "before_cursor_execute", _record)
    try:
        result = ingest_listings(session, listings)
    finally:
        event.remove(connection, "before_cursor_execute", _record)
    assert result.skipped == 0
    return len(statements)


def test_statements_do_not_grow_with_each_listing(db_session) -> None:
    """La base está en otro continente: una consulta por anuncio son minutos."""
    now = datetime.now(timezone.utc)
    new = [_make_nl(source_listing_id=str(i), power_kw=50.0 + 5 * (i % 10)) for i in range(60)]
    seen_again = [nl.model_copy(update={"scraped_at": now + timedelta(hours=6)}) for nl in new]
    cheaper = [
        nl.model_copy(update={"scraped_at": now + timedelta(hours=12), "price": 11000.0}) for nl in new
    ]

    assert _statements(db_session, new) <= 20
    assert _statements(db_session, seen_again) <= 20
    assert _statements(db_session, cheaper) <= 20
    assert _count(db_session, Listing) == 60
    assert _count(db_session, ListingSnapshot) == 120


def test_same_listing_twice_in_one_batch(db_session) -> None:
    first = _make_nl(price=12000.0)
    second = _make_nl(price=11500.10, scraped_at=first.scraped_at + timedelta(minutes=1))

    result = ingest_listings(db_session, [first, second])
    db_session.commit()

    assert (result.listings_created, result.listings_updated, result.skipped) == (1, 1, 0)
    assert _count(db_session, Listing) == 1
    assert _count(db_session, ListingSnapshot) == 2
    events = db_session.scalars(select(ListingEvent).order_by(ListingEvent.id)).all()
    assert [e.event_type for e in events] == [ListingEventType.LISTED, ListingEventType.PRICE_CHANGED]


def test_bad_listing_does_not_lose_or_duplicate_the_rest_of_a_large_batch(db_session) -> None:
    listings = [
        _make_nl(source_listing_id=str(i), brand="V" * 200 if i in (7, 130) else "Volkswagen")
        for i in range(150)
    ]

    result = ingest_listings(db_session, listings)
    db_session.commit()

    assert (result.listings_created, result.skipped) == (148, 2)
    assert len(set(result.affected_listing_ids)) == 148
    assert _count(db_session, Listing) == 148
    assert _count(db_session, ListingSnapshot) == 148
    assert _count(db_session, ListingEvent) == 148
    assert _count(db_session, Vehicle) == 1


def test_search_page_does_not_erase_the_co2(db_session) -> None:
    ingest_listings(db_session, [_make_nl(co2_g_km=118.0)])
    ingest_listings(
        db_session, [_make_nl(price=11_500.0, scraped_at=datetime.now(timezone.utc) + timedelta(hours=1))]
    )
    latest = db_session.scalar(select(ListingSnapshot).order_by(ListingSnapshot.scraped_at.desc()).limit(1))
    assert (float(latest.price), latest.raw_data["co2_g_km"]) == (11_500.0, 118.0)


def test_initial_price_and_detail_data_survive_new_searches(db_session) -> None:
    published = datetime(2026, 10, 1, tzinfo=timezone.utc)
    ingest_listings(db_session, [_make_nl(price=12_000, published_at=published)])
    listing = db_session.scalar(select(Listing))
    snapshot = db_session.scalar(select(ListingSnapshot))
    snapshot.raw_data = {**snapshot.raw_data, "weight_kg": 1300.0, "co2_g_km": 120.0}
    db_session.flush()

    later = datetime.now(timezone.utc) + timedelta(hours=6)
    ingest_listings(db_session, [_make_nl(price=11_000, scraped_at=later)])

    db_session.refresh(listing)
    assert (float(listing.initial_price), listing.published_at) == (12_000.0, published)
    last = db_session.scalar(select(ListingSnapshot).order_by(ListingSnapshot.id.desc()).limit(1))
    assert (float(last.price), last.raw_data["weight_kg"], last.raw_data["co2_g_km"]) == (11_000.0, 1300.0, 120.0)


def test_photo_order_is_not_a_change_but_a_corrected_fuel_is(db_session) -> None:
    photos = ["https://x/b.jpg", "https://x/B.jpg", "https://x/ñ.jpg", "https://x/a.jpg"]
    ingest_listings(db_session, [_make_nl(image_urls=photos, fuel="hybrid")])

    same = ingest_listings(db_session, [_make_nl(image_urls=photos[::-1], fuel="hybrid")])
    assert (same.snapshots_appended, same.changed_listing_ids) == (0, [])

    corrected = ingest_listings(db_session, [_make_nl(image_urls=photos, fuel="plug-in-hybrid")])
    assert (corrected.snapshots_appended, corrected.events_emitted) == (1, 0)


def test_specs_are_saved_once_known_and_then_kept(db_session) -> None:
    def seen(hours: int, specs: dict) -> list[dict]:
        at = datetime.now(timezone.utc) + timedelta(hours=hours)
        ingest_listings(db_session, [_make_nl(scraped_at=at, specs=specs)])
        raws = db_session.scalars(select(ListingSnapshot.raw_data).order_by(ListingSnapshot.id))
        return [raw.get("specs", {}) for raw in raws]

    assert seen(0, {}) == [{}]
    assert seen(6, {"generation": 136}) == [{}, {"generation": 136}]
    # Ni desaparecen ni cambian en cada turno si dos páginas del portal no coinciden.
    assert len(seen(12, {})) == 2
    assert len(seen(18, {"generation": 140})) == 2
    assert seen(24, {"body": 1})[-1] == {"generation": 136, "body": 1}


def test_photos_are_saved_only_when_they_change(db_session) -> None:
    from app.services.listings_query import get_listing_detail, list_listings

    start = datetime(2026, 8, 1, tzinfo=timezone.utc)
    steps = [
        ({"price": 12_000}, ["https://x/1.jpg", "https://x/2.jpg"]),
        ({"price": 11_000}, ["https://x/1.jpg", "https://x/2.jpg"]),
        ({"price": 11_000}, ["https://x/3.jpg"]),
        ({"price": 10_000}, ["https://x/3.jpg"]),
        ({"price": 10_000}, []),
        ({"price": 9_000}, []),
    ]
    for day, (data, photos) in enumerate(steps):
        ad = _make_nl(scraped_at=start + timedelta(days=day), image_urls=photos, **data)
        assert ingest_listings(db_session, [ad]).snapshots_appended == 1
        # La web enseña siempre las actuales, estén en el último snapshot o en uno anterior.
        db_session.expire_all()
        items, _ = list_listings(db_session)
        assert items[0]["image_urls"] == photos
        assert get_listing_detail(db_session, items[0]["id"])["image_urls"] == photos

    raws = db_session.scalars(select(ListingSnapshot.raw_data).order_by(ListingSnapshot.id)).all()
    assert ["image_urls" in raw for raw in raws] == [True, False, True, False, True, False]


def test_ads_saved_the_old_way_are_not_repeated(db_session) -> None:
    """Los snapshots anteriores a este formato llevan todos los campos y las fotos."""
    ad = _make_nl(image_urls=["https://x/1.jpg"])
    ingest_listings(db_session, [ad])
    snapshot = db_session.scalar(select(ListingSnapshot))
    snapshot.raw_data = ad.model_dump(mode="json")
    db_session.flush()
    result = ingest_listings(db_session, [ad])
    assert (result.snapshots_appended, result.changed_listing_ids) == (0, [])
