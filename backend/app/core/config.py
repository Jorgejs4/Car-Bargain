from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parents[3]
_ENV_FILE = _REPO_ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Car Deal Radar API"
    environment: str = "development"
    database_url: str = "postgresql+psycopg://carbargains:carbargains@localhost:5432/carbargains"
    redis_url: str = "redis://localhost:6379/0"
    secret_key: str = "dev-secret-change-me"

    # «Entrar con Google»: ID de cliente web de Google Cloud (no es secreto). Vacío → sin botón.
    google_client_id: str | None = None

    r2_endpoint: str | None = None
    r2_access_key: str | None = None
    r2_secret_key: str | None = None
    r2_bucket: str | None = None
    scraper_proxy: str | None = None
    # `celery` es la opción recomendada en Oracle. `github` deja el disparo
    # periódico a .github/workflows/scrape-trigger.yml.
    scraper_scheduler: str = "celery"

    # Ningún modelo está escrito aquí: los descubre el censo (`workers/market_census.py`).
    # Se siguen tantos como caben en la base de datos gratuita, entre los que tienen en España
    # anuncios suficientes para aprender su precio.
    scraper_followed_models: int = 40
    scraper_min_spain_ads: int = 400
    # Consultas del censo por turno, a una cada 5 s: el primero tarda un par de días.
    scraper_census_requests: int = 120
    # Por turno: 5 modelos x 8 países x 2 páginas, unos 9 minutos.
    scraper_models_per_run: int = 5
    scraper_pages: int = 2
    # España es donde se vende, así que su precio necesita muchos más anuncios.
    # 5 modelos x (40 páginas + los años flojos) por turno: unos 35 minutos, y todos
    # en dos días, antes de que un anuncio no visto caduque (7 días).
    scraper_spain_models_per_run: int = 5
    scraper_spain_pages: int = 40
    # Un año de matriculación con menos coches que estos en España se busca aparte. Con más
    # de 30 comparables el error de la valoración apenas baja.
    scraper_spain_min_per_year: int = 30
    scraper_spain_max_years: int = 12

    # coches.net: bloquea al pedir más de unas 5 páginas seguidas, así que se va despacio: por
    # turno, la página de una marca y tres de una de sus familias.
    coches_net_pages: int = 4
    # Fichas de coches.net por turno y segundos entre una y otra, por el mismo motivo.
    coches_net_details_per_run: int = 40
    coches_net_detail_seconds: int = 60
    # Fichas por turno entre todos los portales: a una por segundo, acaban antes de valorar.
    details_per_run: int = 1500

    # Horas sin ver una oportunidad en las búsquedas para volver a abrir su ficha.
    recheck_after_hours: int = 48
    # Margen neto mínimo (€) para llamar oportunidad a un coche: por debajo no compensa
    # el trabajo ni el riesgo de equivocarse en el precio.
    # Si cambia, cambiar también el texto de «Solo oportunidades» en `FilterForm.tsx`.
    min_net_margin: float = 500.0
    # Perfil con el que se calculan las oportunidades publicadas y los avisos; la web deja
    # elegir otro (`engines/resale_costs.py`).
    buyer_profile: Literal["particular", "professional", "professional_no_vat_id"] = "particular"
    # Comunidad con la que se publican las oportunidades y los avisos, para el ITP y el
    # impuesto de matriculación (código de `resale_costs.TRANSFER_TAX`). La web deja elegir
    # otra. Vacío: tipos estatales.
    buyer_region: str = "AN"

    # Clave compartida de los endpoints internos POST /internal/* (no públicos).
    internal_api_key: str = "dev-internal-key-change-me"

    # Orígenes CORS permitidos para la API (dev: el frontend Next.js local).
    cors_origins: list[str] = ["http://localhost:3000"]

    status_stale_after_hours: int = 6
    status_removed_after_hours: int = 48
    status_stale_after_misses: int = 3
    status_removed_after_misses: int = 8
    # Días sin volver a ver un anuncio para dejar de ofrecerlo (pasa a STALE, nunca
    # a REMOVED: las búsquedas por modelo no recorren todo el portal).
    status_unseen_stale_days: int = 7
    # MB ocupados a partir de los que se borran los anuncios que hace más que no se ven. Neon
    # gratis admite 1.024 en disco, y el disco llega a ser vez y media lo ocupado.
    database_max_mb: int = 600
    # JSON: {"mobile_de": {"stale_after_hours": 6, "removed_after_hours": 48}, ...}
    # Sobrescribe los valores globales por fuente (umbrales configurables por fuente).
    status_thresholds_json: str | None = None

    # TTL del lock Redis anti-solapamiento del scraper (en segundos).
    scraper_lock_ttl_seconds: int = 3600

    # Detección de daños visuales (CV, Fase 3).
    cv_enabled: bool = True
    cv_model_path: str = str(Path(__file__).resolve().parents[2] / "cv_model" / "clip-vit-b32-int8.onnx")
    # Guardar las fotos analizadas. En el servidor no: su disco es de 1 GB.
    cv_keep_photos: bool = True
    # Probabilidad mínima para considerar daño visible en una foto (`docs/DETECTOR_DANOS.md`).
    # Por debajo de 0,5 el detector de carrocería ya da la foto por sana.
    exterior_damage_prob_min: float = 0.5
    interior_damage_prob_min: float = 0.65
    # Anuncios por turno, hora y media en el servidor. Con más, la base de datos no llega a
    # dormirse y se agotan las 100 horas al mes del plan gratuito.
    cv_listings_per_run: int = 600
    # Fotos analizadas por anuncio: bastan para ver exterior e interior.
    cv_max_images: int = 16
    # Penalización de riesgo cuando el texto dice "sin accidentes" pero la foto muestra daño.
    contradiction_tolerance: float = 0.3

    # Vehicle matching (Fase 5). Umbrales de confianza para cada estrategia.
    match_fuzzy_threshold: float = 0.85  # confianza mínima para aceptar un match fuzzy

    # Alertas por email (Fase 10). SMTP estándar (Gmail, Outlook, Resend, etc.).
    # Dejar smtp_host vacío → se desactivan los envíos (solo notificaciones web).
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_use_tls: bool = True
    smtp_from: str | None = None
    alert_email_to: str | None = None

    # Avisos al móvil: contacto que Web Push exige junto a la firma (solo dominio, sin ruta).
    push_contact: str = "https://car-bargains-frontend.vercel.app"

    @field_validator("database_url")
    @classmethod
    def use_psycopg_driver(cls, url: str) -> str:
        """Acepta la cadena tal como la copian Neon y otros proveedores."""
        scheme, separator, rest = url.strip().partition("://")
        if scheme in {"postgres", "postgresql"}:
            scheme = "postgresql+psycopg"
        return f"{scheme}{separator}{rest}"

    @model_validator(mode="after")
    def validate_production_secrets(self) -> "Settings":
        """No permitir arrancar producción con las credenciales de desarrollo."""
        if self.environment.lower() in {"production", "prod"}:
            self.require_own_secrets()
        return self

    def require_own_secrets(self) -> None:
        """Las claves de desarrollo están publicadas en el repositorio."""
        if self.secret_key == "dev-secret-change-me":
            raise ValueError("SECRET_KEY debe configurarse en producción")
        if self.internal_api_key == "dev-internal-key-change-me":
            raise ValueError("INTERNAL_API_KEY debe configurarse en producción")

    @property
    def uses_remote_database(self) -> bool:
        return urlsplit(self.database_url).hostname not in {"localhost", "127.0.0.1", "::1", "db"}


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
