"""Una petición con datos imposibles es un error de quien la hace: 422, nunca 500."""

import pytest
from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize(
    "url",
    [
        "/api/v1/listings?year_min=99999999999",
        "/api/v1/listings?mileage_max=99999999999999999999999",
        "/api/v1/listings?page=99999999999999999999999",
        "/api/v1/listings?price_min=1e1000000",
        "/api/v1/listings?brand=%00",
        "/api/v1/listings/99999999999",
        "/api/v1/vehicles/99999999999/market",
    ],
)
def test_impossible_values_are_rejected(url):
    response = client.get(url)

    assert response.status_code == 422, response.text
    assert response.json()["detail"]


@pytest.mark.parametrize("value", ["NaN", "1e400", '"\\ud800"'])
def test_rejected_body_is_not_echoed_back(value):
    """El valor rechazado puede no caber en JSON, y puede ser una contraseña."""
    response = client.post(
        "/api/v1/auth/login",
        content=f'{{"email": "a@example.com", "password": {value}}}',
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422, response.text
    error = response.json()["detail"][0]
    assert error["loc"] == ["body", "password"]
    assert error["msg"]
    assert "input" not in error


def test_text_that_cannot_be_encoded_is_rejected():
    token = client.post(
        "/api/v1/auth/register", json={"email": "medio@example.com", "password": "password12345"}
    ).json()["access_token"]

    response = client.put(
        "/api/v1/users/me/preferences",
        content='{"fuel": "\\ud800"}',
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )

    assert response.status_code == 422, response.text
