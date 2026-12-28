from datetime import datetime, timedelta, timezone

import pytest
from app.models import (
    AlertPreference,
    FavoriteListing,
    Listing,
    ListingEvent,
    ListingEventType,
    ListingSnapshot,
    ListingStatus,
    Notification,
    SavedSearch,
    Vehicle,
)
from app.services.alerts import evaluate_alerts
from app.services.saved_search import search_filters


def _make_listing(db, **kwargs) -> Listing:
    defaults = {
        "source": "mobile_de",
        "source_listing_id": "x",
        "first_seen_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc),
        "status": ListingStatus.ACTIVE,
        "country": "DE",
        "is_historical": False,
        "text_signals": {
            "deal_eligible": True,
            "has_problem": False,
            "description_available": True,
        },
    }
    defaults.update(kwargs)
    li = Listing(**defaults)
    db.add(li)
    db.flush()
    return li


def _make_snapshot(db, listing_id: int, **kwargs) -> ListingSnapshot:
    defaults = {
        "listing_id": listing_id,
        "scraped_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc),
        "price": 10000.0,
        "mileage": 50000,
    }
    defaults.update(kwargs)
    snap = ListingSnapshot(**defaults)
    db.add(snap)
    db.flush()
    return snap


def test_a_new_account_gets_the_opportunities(db_session) -> None:
    """Sin configurar nada; no depende de haber abierto antes la campana."""
    li = _make_listing(db_session, net_margin=2000.0)
    _make_snapshot(db_session, li.id)
    result = evaluate_alerts(db_session, "ana@example.com")
    assert (result.checked, result.notified) == (1, 1)


def test_evaluate_with_price_filter_excludes(db_session) -> None:
    pref = AlertPreference(user_key="ana@example.com", max_purchase_price=5000.0)
    db_session.add(pref)
    db_session.flush()

    li = _make_listing(db_session)
    _make_snapshot(db_session, li.id, price=10000.0)
    db_session.commit()

    result = evaluate_alerts(db_session, "ana@example.com")
    assert result.checked == 1
    assert result.matched == 0
    assert result.notified == 0


def test_evaluate_with_matching_creates_notification(db_session) -> None:
    pref = AlertPreference(user_key="ana@example.com", max_purchase_price=15000.0, min_profit=500.0)
    db_session.add(pref)
    db_session.flush()

    li = _make_listing(db_session)
    _make_snapshot(db_session, li.id, price=10000.0)
    li.country = "ES"
    li.net_margin = 600.0
    db_session.commit()

    result = evaluate_alerts(db_session, "ana@example.com")
    assert result.matched == 1
    assert result.notified == 1
    assert db_session.query(Notification).count() == 1


def test_configured_profit_filter_rejects_missing_profit(db_session) -> None:
    pref = AlertPreference(user_key="ana@example.com", min_profit=500.0)
    db_session.add(pref)
    db_session.flush()
    li = _make_listing(db_session, absolute_margin=None)
    _make_snapshot(db_session, li.id)
    db_session.commit()

    result = evaluate_alerts(db_session, "ana@example.com")
    assert result.matched == 0
    assert result.notified == 0


def test_disabled_web_notifications_are_not_created(db_session) -> None:
    pref = AlertPreference(user_key="ana@example.com", notify_web=False, notify_email=True)
    db_session.add(pref)
    db_session.flush()
    li = _make_listing(db_session, net_margin=2000.0)
    _make_snapshot(db_session, li.id)
    db_session.commit()

    result = evaluate_alerts(db_session, "ana@example.com")
    assert result.matched == 1
    assert result.notified == 1
    assert db_session.query(Notification).count() == 1


def test_evaluate_dedupes_existing_notifications(db_session) -> None:
    pref = AlertPreference(user_key="ana@example.com", max_purchase_price=15000.0)
    db_session.add(pref)
    db_session.flush()

    li = _make_listing(db_session)
    _make_snapshot(db_session, li.id, price=10000.0)
    db_session.commit()

    evaluate_alerts(db_session, "ana@example.com")
    db_session.commit()

    result = evaluate_alerts(db_session, "ana@example.com")
    assert result.deduped == 1
    assert result.notified == 0
    assert db_session.query(Notification).count() == 1


def test_evaluate_skips_non_active_and_historical(db_session) -> None:
    pref = AlertPreference(user_key="ana@example.com", max_purchase_price=50000.0)
    db_session.add(pref)
    db_session.flush()

    li_removed = _make_listing(db_session, source="x1", source_listing_id="r", status=ListingStatus.REMOVED)
    _make_snapshot(db_session, li_removed.id, price=10000.0)
    li_hist = _make_listing(db_session, source="x2", source_listing_id="h", is_historical=True)
    _make_snapshot(db_session, li_hist.id, price=10000.0)
    db_session.commit()

    result = evaluate_alerts(db_session, "ana@example.com")
    assert result.checked == 0


def test_region_filter(db_session) -> None:
    pref = AlertPreference(user_key="ana@example.com", region="ES")
    db_session.add(pref)
    db_session.flush()

    li_de = _make_listing(db_session, source="x1", source_listing_id="d", country="DE")
    _make_snapshot(db_session, li_de.id, price=10000.0)
    li_es = _make_listing(db_session, source="x2", source_listing_id="e", country="ES")
    _make_snapshot(db_session, li_es.id, price=10000.0)
    db_session.commit()

    result = evaluate_alerts(db_session, "ana@example.com")
    assert result.checked == 2
    assert result.notified == 1
    notif = db_session.query(Notification).one()
    assert notif.listing_id == li_es.id


def test_profit_filters_use_the_margin_in_spain(db_session) -> None:
    """Una gran rebaja en origen no avisa si no deja dinero al venderlo en España."""
    db_session.add(AlertPreference(user_key="ana@example.com", min_profit=500.0, min_roi=0.1))
    for source_id, margin in (("sin_margen", 85.0), ("con_margen", 3000.0)):
        li = _make_listing(db_session, source_listing_id=source_id, country="DE", absolute_margin=9536.0)
        li.total_cost_es = 12000.0
        li.cross_border_margin = margin
        li.predicted_price_es = 12000.0 + margin
        li.net_margin = margin - 1200.0
        _make_snapshot(db_session, li.id, price=10000.0)
    db_session.commit()

    assert evaluate_alerts(db_session, "ana@example.com").notified == 1
    assert db_session.query(Notification).one().body["net_margin"] == 1800.0


def test_without_filters_only_opportunities_are_notified(db_session) -> None:
    """Una cuenta sin filtros recibía un aviso por cada anuncio limpio."""
    db_session.add(AlertPreference(user_key="ana@example.com"))
    for source_id, net in (("nada", None), ("poco", 499.0), ("bueno", 500.0)):
        li = _make_listing(db_session, source_listing_id=source_id, net_margin=net)
        _make_snapshot(db_session, li.id)
    db_session.commit()

    assert evaluate_alerts(db_session, "ana@example.com").notified == 1
    assert db_session.query(Notification).one().listing_id == li.id


def test_repeated_ads_send_a_single_alert(db_session) -> None:
    db_session.add(AlertPreference(user_key="ana@example.com", max_purchase_price=15000.0))
    ads = [_make_listing(db_session, source_listing_id=city) for city in ("sevilla", "madrid")]
    for li in ads:
        _make_snapshot(db_session, li.id, price=10000.0)
    ads[1].duplicate_of_id = ads[0].id
    db_session.commit()

    assert evaluate_alerts(db_session, "ana@example.com").notified == 1


def test_alert_filters_use_the_ad_data(db_session) -> None:
    vehicle = Vehicle(brand="BMW", model="320", year=2020, fuel="diesel")
    db_session.add(vehicle)
    db_session.flush()
    db_session.add(AlertPreference(user_key="ana@example.com", year_min=2020, fuel="diesel"))
    for source_id, own in (("viejo", {"year": 2019}), ("otro", {"fuel": "petrol"}), ("bueno", {})):
        listing = _make_listing(db_session, source_listing_id=source_id, vehicle_id=vehicle.id)
        _make_snapshot(db_session, listing.id, raw_data=own)
    evaluate_alerts(db_session, "ana@example.com")
    notified = db_session.query(Notification).one()
    assert notified.listing_id == listing.id
    assert notified.body["year"] == 2020


NOW = datetime.now(timezone.utc)
USER = "ana@example.com"


def _reprice(db, listing: Listing, old: float, new: float, *, at: datetime = NOW) -> None:
    """Cambio de precio tal y como lo guarda la ingesta."""
    _make_snapshot(db, listing.id, price=new, scraped_at=at)
    db.add(
        ListingEvent(
            listing_id=listing.id,
            event_type=ListingEventType.PRICE_CHANGED,
            event_timestamp=at,
            old_value={"price": str(old)},
            new_value={"price": str(new)},
        )
    )
    db.flush()


def _golf(db, source_id: str, *, seen: datetime, price: float = 10_000.0) -> Listing:
    vehicle = Vehicle(brand="Volkswagen", model="Golf", year=2019, fuel="petrol")
    db.add(vehicle)
    db.flush()
    listing = _make_listing(db, source_listing_id=source_id, vehicle_id=vehicle.id, first_seen_at=seen)
    _make_snapshot(db, listing.id, price=price, scraped_at=seen)
    return listing


def test_saved_search_only_notifies_what_changed_since_it_was_saved(db_session) -> None:
    saved = NOW - timedelta(days=1)
    db_session.add(
        SavedSearch(
            user_key=USER,
            name="Golf barato",
            filters={"brand": "Volkswagen", "price_max": "10500", "gangas": "no"},
            notify_since=saved,
        )
    )
    before, after = saved - timedelta(days=3), saved + timedelta(hours=2)
    _golf(db_session, "ya_estaba", seen=before)
    new = _golf(db_session, "nuevo", seen=after)
    _golf(db_session, "caro", seen=after, price=20_000.0)
    cheaper = _golf(db_session, "rebajado", seen=before, price=11_000.0)
    _reprice(db_session, cheaper, 11_000, 10_400, at=after)
    db_session.commit()

    assert evaluate_alerts(db_session, USER).notified == 2
    sent = db_session.query(Notification).all()
    assert {n.listing_id for n in sent} == {new.id, cheaper.id}
    assert {(n.body["kind"], n.body["search"]) for n in sent} == {("search", "Golf barato")}
    assert {n.listing_id: n.body["is_new"] for n in sent} == {new.id: True, cheaper.id: False}
    # Nada se repite, y un cambio de precio posterior sí es noticia.
    assert evaluate_alerts(db_session, USER).notified == 0
    _reprice(db_session, new, 10_000, 10_200, at=after + timedelta(hours=1))
    assert evaluate_alerts(db_session, USER).notified == 1
    last = db_session.query(Notification).order_by(Notification.id.desc()).first()
    assert (last.listing_id, last.body["price"], last.body["is_new"]) == (new.id, 10_200.0, False)


def test_a_car_is_notified_once_by_its_most_specific_reason(db_session) -> None:
    """Es a la vez favorito que baja, coche de una búsqueda y oportunidad."""
    listing = _golf(db_session, "todo", seen=NOW - timedelta(hours=5))
    listing.net_margin, listing.text_signals = 2000.0, {"deal_eligible": True}
    db_session.add_all([
        FavoriteListing(user_key=USER, listing_id=listing.id, created_at=NOW - timedelta(hours=4)),
        SavedSearch(user_key=USER, name="x", filters={"gangas": "no"}, notify_since=NOW - timedelta(days=1)),
    ])
    _reprice(db_session, listing, 10_000, 9_000)
    assert evaluate_alerts(db_session, USER).notified == 1
    assert db_session.query(Notification).one().body["kind"] == "price_drop"


@pytest.mark.parametrize(("warnings", "notified"), [(["suspicious_price"], 0), (["unknown_co2"], 1)])
def test_a_price_too_good_to_be_true_is_not_notified(db_session, warnings, notified) -> None:
    """Ni aunque la cuenta no pida margen."""
    db_session.add(AlertPreference(user_key=USER, max_purchase_price=20_000))
    li = _make_listing(db_session, market_analysis={"warnings": warnings})
    _make_snapshot(db_session, li.id)
    assert evaluate_alerts(db_session, USER).notified == notified


def test_silenced_search_does_not_notify(db_session) -> None:
    db_session.add(
        SavedSearch(
            user_key=USER, name="x", filters={"gangas": "no"}, notify=False, notify_since=NOW - timedelta(days=1)
        )
    )
    _golf(db_session, "nuevo", seen=NOW)
    assert evaluate_alerts(db_session, USER).notified == 0


def test_favorite_notifies_each_price_drop_once(db_session) -> None:
    listing = _golf(db_session, "favorito", seen=NOW - timedelta(days=9))
    db_session.add(
        FavoriteListing(user_key=USER, listing_id=listing.id, created_at=NOW - timedelta(days=5))
    )
    # Bajó antes de guardarlo: no es noticia.
    _reprice(db_session, listing, 11_000, 10_000, at=NOW - timedelta(days=6))
    assert evaluate_alerts(db_session, USER).notified == 0

    _reprice(db_session, listing, 10_000, 9_500, at=NOW - timedelta(hours=3))
    assert [evaluate_alerts(db_session, USER).notified for _ in range(2)] == [1, 0]
    body = db_session.query(Notification).one().body
    assert (body["kind"], body["old_price"], body["price"]) == ("price_drop", 10_000.0, 9_500.0)

    _reprice(db_session, listing, 9_500, 9_900, at=NOW - timedelta(hours=2))
    assert evaluate_alerts(db_session, USER).notified == 0  # ha subido
    _reprice(db_session, listing, 9_900, 9_000, at=NOW - timedelta(hours=1))
    assert evaluate_alerts(db_session, USER).notified == 1


def test_saved_parameters_mean_the_same_as_on_the_web() -> None:
    assert search_filters({}) == {"only_clean": True, "min_net_margin": 500.0}
    assert search_filters({"min_margin": "2000"})["min_net_margin"] == 2000.0
    assert search_filters({"gangas": "no", "min_days_on_sale": "nan"}) == {}
    assert search_filters(
        {"gangas": "no", "model": "Golf", "year_min": "2018", "price_max": "", "sort": "x", "price_dropped": "true"}
    ) == {"model": "Golf", "year_min": 2018.0, "price_dropped": True}
