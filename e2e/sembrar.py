"""Llena una base LOCAL de pruebas pasando por el mismo camino que producción.

Los anuncios entran por `ingest_listings` y los márgenes los calcula `score_bargains`,
así que las pruebas de la web comprueban también esas dos piezas.
"""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import app.models  # noqa: E402,F401
from app.db.base import Base  # noqa: E402
from app.db.session import engine  # noqa: E402
from app.models import Listing, User  # noqa: E402
from app.services.auth import hash_password  # noqa: E402
from app.services.ingest import ingest_listings  # noqa: E402
from scrapers.base.models import NormalizedListing  # noqa: E402
from sqlalchemy import select, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402
from workers import tasks  # noqa: E402

EMAIL, CLAVE = "pruebas@example.com", "clave-de-pruebas"


def anuncio(ident: str, pais: str, precio: int, km: int) -> NormalizedListing:
    ahora = datetime.now(timezone.utc)
    return NormalizedListing(
        source="autoscout24" if pais != "ES" else "coches_net",
        source_listing_id=ident,
        url=f"https://example.test/{ident}",
        country=pais,
        brand="Skoda",
        model="Octavia",
        title=f"Skoda Octavia {ident}",
        price=precio,
        year=2020,
        mileage=km,
        fuel="diesel",
        transmission="manual",
        power_kw=110,
        co2_g_km=125,
        seller_type="dealer",
        published_at=ahora - timedelta(days=10),
        scraped_at=ahora,
    )


def sembrar() -> None:
    url = make_url(str(engine.url))
    # Esto borra tablas: nunca contra una base que no sea de pruebas y de esta máquina.
    if url.host not in ("localhost", "127.0.0.1") or not url.database.endswith("_e2e"):
        raise SystemExit(f"me niego a sembrar en {url.host}/{url.database}")
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    Base.metadata.create_all(engine)

    anuncios = [anuncio(f"es-{i}", "ES", 22000 + i * 150, 60000 + i * 1000) for i in range(15)]
    anuncios += [anuncio(f"de-{i}", "DE", 13000 + i * 200, 62000 + i * 1000) for i in range(6)]
    with Session(engine) as db:
        ingest_listings(db, anuncios)
        for listing in db.scalars(select(Listing)):
            listing.text_signals = {
                "detail_fetched": True,
                "specs_read": True,
                "offer_checked": True,
                "deal_eligible": True,
                "analyzer_version": tasks.ANALYZER_VERSION,
            }
        db.add(User(email=EMAIL, password_hash=hash_password(CLAVE)))
        db.commit()
    tasks.score_bargains()


if __name__ == "__main__":
    sembrar()
