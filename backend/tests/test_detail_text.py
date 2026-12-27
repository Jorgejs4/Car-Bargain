import pytest
from scrapers.base.detail import (
    extract_detail_text,
    extract_record_description,
    html_to_text,
    seller_type,
)


def test_extract_record_description_from_nested_payload() -> None:
    record = {"vehicle": {"sellerDescription": "Vehículo cuidado y revisado."}}

    assert extract_record_description(record) == "Vehículo cuidado y revisado."


def test_extract_detail_text_from_metadata_and_next_data() -> None:
    html = """
    <html><head>
      <meta property="og:title" content="BMW 320d" />
      <script id="__NEXT_DATA__" type="application/json">
        {"props":{"pageProps":{"listing":{"description":"Sin accidentes, garantía incluida."}}}}
      </script>
    </head></html>
    """

    result = extract_detail_text(html)
    assert result["title"] == "BMW 320d"
    assert result["description"] == "Sin accidentes, garantía incluida."


def test_text_encoded_twice_is_cleaned_without_touching_the_seller_signs() -> None:
    raw = "Historique d&amp;#039;entretien&amp;#13&lt;hr&gt;<b>Bon état</b><br />Moins de < 100.000 km y > 2 llaves"

    text = html_to_text(raw)

    assert text == "Historique d'entretien\nBon état\nMoins de < 100.000 km y > 2 llaves"
    assert html_to_text(text) == text


@pytest.mark.parametrize(
    ("value", "expected"),
    [("PrivateSeller", "private"), ("Private", "private"), ("Particular", "private"),
     ("Dealer", "dealer"), ("Profesional", "dealer"), ("Otro", None), (None, None)],
)
def test_seller_type(value, expected) -> None:
    assert seller_type(value) == expected
