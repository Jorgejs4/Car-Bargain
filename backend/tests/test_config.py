import pytest
from app.core.config import Settings


@pytest.mark.parametrize("scheme", ["postgres", "postgresql", "postgresql+psycopg"])
def test_database_url_accepts_the_provider_string(scheme: str) -> None:
    rest = "user:p%40ss@db.example.test/app?sslmode=require&channel_binding=require"
    settings = Settings(_env_file=None, database_url=f" {scheme}://{rest}\n")
    assert settings.database_url == f"postgresql+psycopg://{rest}"
