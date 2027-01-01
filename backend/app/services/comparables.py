"""Con qué coches se ha comparado un anuncio. Se calcula al pedirlo: no se guarda nada."""

from sqlalchemy.orm import Session

from app.models import Listing
from app.services.manual_valuation import lock, market_models
from app.services.normalization import normalize_identity

# Los que se enseñan de cada país; del resto solo se dice cuántos hay.
SHOWN_PER_COUNTRY = 8


def listing_comparables(session: Session, listing_id: int) -> dict | None:
    """`None` si el anuncio no existe. Sin comparables si ya no cuenta para el mercado."""
    listing = session.get(Listing, listing_id)
    if listing is None:
        return None
    empty = {"learned": False, "markets": {}}
    vehicle = listing.vehicle
    if vehicle is None or listing.is_historical:
        return empty
    identity = normalize_identity(brand=vehicle.brand, model=vehicle.model)
    with lock:
        models = market_models(session, (identity["brand"], identity["model"]))
        # Fuera de los comparables quedan repetidos y subastas, pero también se valoran.
        row = models.row(identity["brand"], identity["model"], listing_id)
        if row is None:
            return empty
        learned, found = models.comparables(row)
    return {
        "learned": learned,
        "markets": {
            country: {
                "total": len(cars),
                "cars": [
                    {
                        "id": car.listing_id,
                        "year": car.year,
                        "mileage": car.km,
                        "version": car.version,
                        "price": car.price,
                        "seller_type": car.seller_type,
                    }
                    for car in cars[:SHOWN_PER_COUNTRY]
                ],
            }
            for country, cars in found.items()
        },
    }
