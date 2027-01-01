from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from app.db.session import engine
from app.models import Listing, ListingSnapshot, ListingStatus
from app.services.ingest import ingest_listings
from app.services.offer_check import check_offer
from scrapers.base.models import NormalizedListing
from sqlalchemy import select
from sqlalchemy.orm import Session
from workers import tasks


def _detail(**values) -> dict:
    return {"active": True, "description": "Gepflegt, unfallfrei.", "declared": {}} | values


@pytest.mark.parametrize(
    ("detail", "expected"),
    [
        (None, "falsa"),
        (_detail(active=False), "falsa"),
        (_detail(description="Skoda mit Tauschmotor, erst 84.000 km."), "falsa"),
        (_detail(declared={"repaired_damage": True, "accident_free": True}), "dudosa"),
        (_detail(description="Motorschaden, für Bastler."), "dudosa"),
        (_detail(), "real"),
    ],
)
def test_the_verdict_comes_from_the_ad_itself(detail, expected) -> None:
    assert check_offer(detail=detail, title="Skoda Octavia", country="DE")[0] == expected


def _opportunity(seen_days_ago: int) -> int:
    ad = NormalizedListing(
        source="autoscout24",
        source_listing_id="recheck-1",
        url="https://example.test/recheck-1",
        country="DE",
        brand="Skoda",
        model="Octavia",
        title="Skoda Octavia",
        price=15000,
        year=2020,
        mileage=80000,
        scraped_at=datetime.now(timezone.utc),
    )
    with Session(engine) as db:
        ingest_listings(db, [ad])
        listing = db.scalars(select(Listing).where(Listing.source_listing_id == "recheck-1")).one()
        listing.text_signals = {
            "detail_fetched": True,
            "specs_read": True,
            "offer_checked": True,
            "analyzer_version": tasks.ANALYZER_VERSION,
        }
        listing.net_margin = 2000.0
        listing.last_seen_at = datetime.now(timezone.utc) - timedelta(days=seen_days_ago)
        listing.last_verified_at = None
        db.commit()
        return listing.id


def test_an_opportunity_not_seen_lately_is_opened_again_and_repriced(committed_session, monkeypatch) -> None:
    listing_id = _opportunity(seen_days_ago=3)
    with Session(engine) as db:
        assert tasks.pending_text_ids(db, 10) == ([], [listing_id])

    monkeypatch.setattr(tasks, "fetch_listing_detail", lambda source, url: _detail(price=14500.0))
    tasks.enrich_listing_text(listing_id)

    with Session(engine) as db:
        latest = db.scalars(
            select(ListingSnapshot)
            .where(ListingSnapshot.listing_id == listing_id)
            .order_by(ListingSnapshot.scraped_at.desc(), ListingSnapshot.id.desc())
        ).first()
        assert latest.price == Decimal(14500)
        assert db.get(Listing, listing_id).status == ListingStatus.ACTIVE
        assert tasks.pending_text_ids(db, 10) == ([], [])


def test_a_recently_seen_checked_opportunity_is_left_alone(committed_session) -> None:
    _opportunity(seen_days_ago=0)
    with Session(engine) as db:
        assert tasks.pending_text_ids(db, 10) == ([], [])
