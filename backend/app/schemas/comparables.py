from pydantic import BaseModel


class ComparableCar(BaseModel):
    id: int
    year: int
    mileage: int | None
    version: str | None
    price: float
    seller_type: str | None


class ComparableMarket(BaseModel):
    total: int
    cars: list[ComparableCar]


class Comparables(BaseModel):
    # True: el precio se aprende de todos los anuncios del modelo, no solo de estos.
    learned: bool
    markets: dict[str, ComparableMarket]
