from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

engine = create_engine(settings.database_url, pool_pre_ping=True)

SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
# Mismas conexiones, sin abrir ni cerrar una transacción: con la base en otro continente,
# cada una de esas órdenes cuesta unos 90 ms. Solo para leer.
ReadSession = sessionmaker(bind=engine.execution_options(isolation_level="AUTOCOMMIT"), autoflush=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_read_db() -> Generator[Session, None, None]:
    with ReadSession() as db:
        yield db
