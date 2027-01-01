from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class ValuationRequest(BaseModel):
    """Datos de un coche visto por el usuario."""

    brand: str = Field(min_length=1, max_length=60)
    model: str = Field(min_length=1, max_length=60)
    year: int = Field(ge=1950)
    mileage: int = Field(ge=0, le=2_000_000)
    fuel: Literal["diesel", "petrol", "electric", "hybrid", "plug-in-hybrid", "lpg", "hydrogen"]
    country: Literal["ES", "DE", "FR", "IT", "NL", "BE", "AT", "LU"] = "ES"
    # Sin el cambio ni la potencia el error esperado es demasiado alto para dar un precio.
    transmission: Literal["manual", "automatic", "semi-automatic"]
    power_kw: float = Field(gt=0, le=2000, allow_inf_nan=False)
    price: float | None = Field(None, gt=0, le=10_000_000, allow_inf_nan=False)
    version: str | None = Field(None, max_length=200)
    co2_g_km: float | None = Field(None, ge=0, le=1000, allow_inf_nan=False)

    @field_validator("year")
    @classmethod
    def _not_future(cls, year: int) -> int:
        if year > datetime.now(timezone.utc).year:
            raise ValueError("El año no puede ser futuro")
        return year


class ValuationResult(BaseModel):
    analysis: dict
    offer: dict
