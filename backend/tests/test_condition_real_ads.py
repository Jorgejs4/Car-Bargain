"""Casos tomados de anuncios reales que el analizador anterior daba por buenos."""

import json

import pytest
from scrapers.base.condition import extract_condition_signals
from scrapers.base.detail import extract_detail_text


def _analyze(text: str, lang="de", declared=None) -> dict:
    return extract_condition_signals(text, lang=lang, description=text, declared=declared)


@pytest.mark.parametrize(
    ("lang", "text", "signal"),
    [
        ("es", "Se vende por problema de motor", "has_engine_issue"),
        ("es", "Coche averiado, precio negociable", "has_mechanical_issue"),
        ("es", "Tiene una avería, se vende tal cual", "has_mechanical_issue"),
        ("es", "Problemas con la caja de cambios", "has_gearbox_issue"),
        ("de", "VW Passat Startet Schlecht Kein Tüv.", "has_mechanical_issue"),
        ("de", "Opel Zafira Tourer Zahnrimmen gerissen", "has_engine_issue"),
        ("de", "Bastler Fahrzeug zum herrichten Ölverlust", "export_or_parts"),
        ("fr", "Véhicule en panne, à réparer", "has_mechanical_issue"),
        ("it", "Motore fuso, da riparare", "has_engine_issue"),
        ("nl", "Motorschade, rijdt niet meer", "has_engine_issue"),
    ],
)
def test_severe_problem_blocks_the_ad(lang: str, text: str, signal: str) -> None:
    result = _analyze(text, lang)
    assert signal in result["problem_types"]
    assert result["has_problem"] is True
    assert result["deal_eligible"] is False


@pytest.mark.parametrize(
    ("lang", "text"),
    [
        ("es", "No tiene averías ni golpes, siempre en garaje"),
        ("es", "Incluye garantía contra averías de motor"),
        ("de", "Kein Unfallwagen, kein Motorschaden, scheckheftgepflegt"),
        ("de", "Rostfrei, Motor und Getriebe einwandfrei"),
        ("de", "Wir kaufen auch Fahrzeuge mit Motorschaden oder Unfallschaden"),
        ("de", "Stoßfänger in Wagenfarbe lackiert"),
        ("fr", "Pare-chocs avant couleur carrosserie"),
    ],
)
def test_healthy_ad_is_not_flagged(lang: str, text: str) -> None:
    result = _analyze(text, lang)
    assert result["problem_types"] == []
    assert result["cosmetic_types"] == []
    assert result["deal_eligible"] is True


def test_later_real_fault_is_found_after_a_negated_one() -> None:
    assert _analyze("Kein Motorschaden. Update: jetzt doch Motorschaden")["has_problem"] is True


def test_cosmetic_wear_is_valued_not_excluded() -> None:
    result = _analyze("Algunos roces en el parachoques", "es")
    assert result["cosmetic_types"] == ["has_cosmetic_damage"]
    assert result["has_problem"] is False
    assert result["deal_eligible"] is True


def test_belgian_ads_are_read_in_dutch_and_french() -> None:
    assert _analyze("Moteur HS", ("nl", "fr"))["has_engine_issue"] is True


def test_state_declared_by_the_portal_wins_over_silent_text() -> None:
    result = _analyze("Schöner Kombi", declared={"currently_damaged": True, "roadworthy": False})
    assert result["problem_types"] == ["not_running", "declared_damaged"]


def test_accident_free_claim_does_not_hide_an_accident() -> None:
    result = _analyze("Unfallfrei. Verkauf als Unfallwagen")
    assert result["has_accident"] is True
    assert result["text_contradiction"] is True


def _page(details: dict) -> str:
    state = json.dumps({"props": {"pageProps": {"listingDetails": details}}})
    seo = "Encuentra tu Kia € 9.395 - AutoScout24: el mayor mercado de automoción"
    return (
        f'<html><head><meta name="description" content="{seo}">'
        f'<script type="application/ld+json">{json.dumps({"description": seo})}</script>'
        f'<script id="__NEXT_DATA__" type="application/json">{state}</script></head></html>'
    )


def test_autoscout24_detail_returns_seller_comment_not_portal_text() -> None:
    detail = extract_detail_text(
        _page(
            {
                "description": "<strong>1. Hand</strong><br />Motorschaden &amp; Rost",
                "vehicle": {
                    "hadAccident": False,
                    "modelGenerationId": 132,
                    "modelVariantId": 136,
                    "trimLineId": None,
                    "firstRegistrationDateRaw": "2005-08-01T00:00:00",
                    "wltp": {"co2EmissionsCombinedWithFallback": {"raw": 217}},
                    "rawData": {"condition": {"damage": {"isCurrentlyDamaged": True, "isRoadworthy": False}}},
                },
            }
        )
    )
    assert detail["description"] == "1. Hand\nMotorschaden & Rost"
    assert detail["co2_g_km"] == 217.0
    assert detail["specs"] == {"generation": 132, "body": 136, "month": 8}
    assert detail["declared"]["currently_damaged"] is True
    assert detail["declared"]["had_accident"] is None


def test_portal_text_alone_is_not_a_description() -> None:
    for seo in (
        "Encuentra tu Kia € 9.395 - AutoScout24: el mayor mercado de automoción",
        "TOYOTA 1.6 VVTi del 2004, disponible en Madrid por 3.599 €. Las mejores ofertas de berlina en Coches.net.",
    ):
        html = f'<html><head><meta name="description" content="{seo}"></head></html>'
        assert extract_detail_text(html)["description"] is None
