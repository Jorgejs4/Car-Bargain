from app.models import (
    AlertPreference,
    Listing,
    ListingSnapshot,
    ListingStatus,
    Notification,
)
from app.services.alerts import evaluate_alerts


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


def test_evaluate_no_preference_returns_zero(db_session) -> None:
    result = evaluate_alerts(db_session, "ana@example.com")
    assert result.checked == 0
    assert result.notified == 0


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
    li.cross_border_margin = 1000.0
    li.predicted_price_es = 11000.0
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
    li = _make_listing(db_session)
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
        _make_snapshot(db_session, li.id, price=10000.0)
    db_session.commit()

    assert evaluate_alerts(db_session, "ana@example.com").notified == 1
    assert db_session.query(Notification).one().body["margin"] == 3000.0


def test_repeated_ads_send_a_single_alert(db_session) -> None:
    db_session.add(AlertPreference(user_key="ana@example.com", max_purchase_price=15000.0))
    ads = [_make_listing(db_session, source_listing_id=city) for city in ("sevilla", "madrid")]
    for li in ads:
        _make_snapshot(db_session, li.id, price=10000.0)
    ads[1].duplicate_of_id = ads[0].id
    db_session.commit()

    assert evaluate_alerts(db_session, "ana@example.com").notified == 1
