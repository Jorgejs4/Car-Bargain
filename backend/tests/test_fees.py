import pytest
from scrapers.base.condition import extract_condition_signals
from scrapers.base.fees import seller_fees


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Frais de mise à la route : 490 €", 490),
        ("Prix hors frais de dossier de 299€ TTC et hors carte grise.", 299),
        ("Frais de dossier et de préparation : 590 ¤ TTC.", 590),
        ("Prix hors frais de mise a la route (a partir de 690 euros TTC )", 690),
        ("Afleverkosten: €995,-", 995),
        ("Bei Verkauf an Privat zzgl.599.-€ für\n- 12 Monate Garantie", 599),
        ("Frais de mise à la route : 699 € (incluant garantie 6 mois)", 699),
        ("Überführungskosten 599 € inkl.", 0),
        ("Bei Verkauf an Privat zzgl.599.-€ für 12 Monate Garantie", 599),
        ("Frais de mise à la route : 690€ (prestation facultative).", 0),
        ("Wij rekenen GEEN afleverkosten !", 0),
        ("16490 € PRIX TOTAL incluant les frais d'intermédiation", 0),
        ("Passaggio di proprietà escluso.", 0),
        ("Hors frais de mise à la route et carte grise", 0),
        (None, 0),
    ],
)
def test_only_mandatory_fees_with_an_amount_count(text, expected) -> None:
    assert seller_fees(text) == expected


def test_fees_are_stored_in_text_signals():
    signals = extract_condition_signals("Frais de mise à la route : 399 €", lang="fr")
    assert signals["seller_fees"] == 399.0
