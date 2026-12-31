from datetime import datetime, timedelta, timezone

import pytest
from app.models import FavoriteListing, Listing, ListingSnapshot, ListingStatus
from app.services import storage
from sqlalchemy import func, select

NOW = datetime(2026, 12, 31, tzinfo=timezone.utc)
MB = 1024 * 1024


def _add(db, sid: str, *, days_unseen: int, status=ListingStatus.STALE, historical=False) -> int:
    seen = NOW - timedelta(days=days_unseen)
    listing = Listing(
        source="autoscout24",
        source_listing_id=sid,
        first_seen_at=seen,
        last_seen_at=seen,
        status=status,
        is_historical=historical,
    )
    db.add(listing)
    db.flush()
    db.add(ListingSnapshot(listing_id=listing.id, scraped_at=seen, price=10_000))
    db.commit()
    return listing.id


def _left(db) -> set[str]:
    return set(db.scalars(select(Listing.source_listing_id)))


@pytest.fixture()
def used(monkeypatch):
    """Finge los MB ocupados."""

    def fake(mb: int) -> None:
        monkeypatch.setattr(storage, "_disk_bytes", lambda _: mb * MB)
        monkeypatch.setattr(storage, "_data_bytes", lambda _: mb * MB)

    return fake


def test_real_size_below_the_limit_deletes_nothing(committed_session) -> None:
    _add(committed_session, "viejo", days_unseen=300)

    result = storage.free_space(committed_session)

    assert result["used_mb"] > 0
    assert result["deleted"] == 0
    assert _left(committed_session) == {"viejo"}


def test_free_gaps_on_disk_do_not_delete_anything(committed_session, monkeypatch) -> None:
    _add(committed_session, "viejo", days_unseen=300)
    before = storage._data_bytes(committed_session)
    monkeypatch.setattr(storage, "_disk_bytes", lambda _: 1000 * MB)

    assert storage.free_space(committed_session, max_mb=700)["deleted"] == 0
    _add(committed_session, "otro", days_unseen=300)
    assert storage._data_bytes(committed_session) > before


def test_deletes_only_what_exceeds_starting_with_the_longest_unseen(committed_session, used) -> None:
    for days in range(1, 11):
        _add(committed_session, f"caducado-{days}", days_unseen=days)
    used(1000)

    result = storage.free_space(committed_session, max_mb=700)

    assert result == {"disk_mb": 1000, "used_mb": 1000, "deleted": 3, "deleted_active": 0}
    assert _left(committed_session) == {f"caducado-{days}" for days in range(1, 8)}
    assert committed_session.scalar(select(func.count()).select_from(ListingSnapshot)) == 7


def test_active_listings_go_last(committed_session, used) -> None:
    _add(committed_session, "activo-visto-ayer", days_unseen=1, status=ListingStatus.ACTIVE)
    _add(committed_session, "activo-visto-hace-6-dias", days_unseen=6, status=ListingStatus.ACTIVE)
    _add(committed_session, "caducado-ayer", days_unseen=1)
    _add(committed_session, "retirado-hoy", days_unseen=0, status=ListingStatus.REMOVED)
    used(1000)

    result = storage.free_space(committed_session, max_mb=300)

    assert (result["deleted"], result["deleted_active"]) == (3, 1)
    assert _left(committed_session) == {"activo-visto-ayer"}


def test_never_deletes_what_cannot_be_recovered(committed_session, used) -> None:
    _add(committed_session, "vendido", days_unseen=300, status=ListingStatus.SOLD)
    _add(committed_session, "historico", days_unseen=300, historical=True)
    favorite = _add(committed_session, "favorito", days_unseen=300)
    committed_session.add(FavoriteListing(user_key="u", listing_id=favorite))
    _add(committed_session, "caducado", days_unseen=1)
    used(1000)

    storage.free_space(committed_session, max_mb=1)

    assert _left(committed_session) == {"vendido", "historico", "favorito"}
