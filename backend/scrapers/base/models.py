"""Contrato común producido por todos los scrapers."""

from datetime import datetime

from pydantic import BaseModel, Field


class NormalizedListing(BaseModel):
    """Anuncio normalizado, independiente de la fuente.

    Toda fuente produce este objeto; si una fuente cambia, solo se adapta su scraper.
    """

    source: str
    source_listing_id: str
    url: str

    brand: str
    model: str
    generation: str | None = None
    variant: str | None = None

    year: int | None = None
    mileage: int | None = None

    fuel: str | None = None
    transmission: str | None = None
    power_kw: float | None = None
    co2_g_km: float | None = None
    weight_kg: float | None = None  # en orden de marcha; lo usa el impuesto francés
    # Ficha técnica con los códigos del propio portal: `generation`, `body`, `engine`, `trim`
    # y `month` (de matriculación). Solo valen para comparar: dos códigos iguales, mismo dato.
    specs: dict[str, int] = Field(default_factory=dict)

    # Extras de la ficha, con los códigos del portal (iguales en todos los países), y la
    # tapicería como la escribe. Solo los trae la ficha de AutoScout24.
    equipment: list[int] | None = None
    upholstery: str | None = None

    price: float
    currency: str = "EUR"
    # Precio publicado cuando exige financiar; `price` es entonces el de contado.
    financed_price: float | None = None

    seller_type: str | None = None

    country: str
    city: str | None = None

    title: str
    description: str | None = None
    seller_comment: str | None = None

    image_urls: list[str] = Field(default_factory=list)

    # True si los datos provienen de una fuente histórica (p. ej. Wayback Machine),
    # no del scrape en vivo. Los históricos nunca entran en el panel de activos.
    is_historical: bool = False

    # Fecha de publicación según el portal, si la da.
    published_at: datetime | None = None

    scraped_at: datetime
