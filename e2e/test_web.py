"""Recorridos de usuario por todo lo que ofrece la web."""

import json
import os
import re
import subprocess
import sys
import urllib.request

import pytest
from conftest import API, RAIZ, WEB
from playwright.sync_api import expect
from sembrar import CLAVE, EMAIL


def api(ruta: str):
    with urllib.request.urlopen(API + ruta, timeout=30) as r:
        return json.load(r)


def oportunidad() -> int:
    return api("/api/v1/listings?region=EU&only_opportunities=true&page_size=1")["items"][0]["id"]


def entrar(pagina) -> None:
    pagina.goto(f"{WEB}/login")
    pagina.wait_for_load_state("networkidle")
    pagina.get_by_label("Email").fill(EMAIL)
    pagina.get_by_label("Contraseña").fill(CLAVE)
    pagina.get_by_role("button", name="Iniciar sesión").click()
    pagina.wait_for_url(lambda u: "/login" not in u)


def abrir(pagina, ruta: str) -> None:
    pagina.goto(WEB + ruta)
    pagina.wait_for_load_state("networkidle")


def test_every_page_on_phone_and_desktop(servidores, tmp_path) -> None:
    """Las páginas salen de frontend/app: una nueva se prueba sin tocar nada."""
    r = subprocess.run(
        [sys.executable, str(RAIZ / "scripts/agente/probar_app.py"), "--web", WEB, "--salida", str(tmp_path)],
        env=os.environ | {"CARBARGAINS_API": API},
        capture_output=True, text=True, timeout=600,
    )
    assert r.returncode == 0 and "\n0 fallos" in r.stdout, r.stdout + r.stderr[-2000:]
    assert "sin probar" not in r.stdout, r.stdout


def test_opportunities_show_a_margin(pagina) -> None:
    abrir(pagina, "/?region=EU")
    expect(pagina.get_by_text(re.compile("de margen neto")).first).to_be_visible()


def test_private_pages_ask_to_sign_in(pagina) -> None:
    for ruta in ("/favoritos", "/busquedas-guardadas", "/preferencias"):
        abrir(pagina, ruta)
        expect(pagina.get_by_text("Inicia sesión para continuar")).to_be_visible()


def test_wrong_password_is_rejected(pagina) -> None:
    abrir(pagina, "/login")
    pagina.get_by_label("Email").fill(EMAIL)
    pagina.get_by_label("Contraseña").fill("otra-clave-mala")
    pagina.get_by_role("button", name="Iniciar sesión").click()
    expect(pagina.get_by_text("No se pudo iniciar sesión")).to_be_visible()


def test_favorite_is_saved_listed_and_removed(pagina) -> None:
    entrar(pagina)
    abrir(pagina, f"/listings/{oportunidad()}")
    pagina.get_by_role("button", name="Añadir a favoritos").first.click()
    expect(pagina.get_by_role("button", name="Quitar de favoritos").first).to_be_visible()
    abrir(pagina, "/favoritos")
    pagina.get_by_role("button", name="Quitar de favoritos").click()
    pagina.reload()
    expect(pagina.get_by_text("Aún no tienes favoritos")).to_be_visible()


def test_search_is_saved_reopened_and_deleted(pagina) -> None:
    entrar(pagina)
    abrir(pagina, "/?region=EU&year_min=2018")
    pagina.get_by_role("button", name=re.compile("Guardar esta búsqueda")).or_(
        pagina.get_by_text("Guardar esta búsqueda")
    ).first.click()
    campo = pagina.locator("aside input[type=text], aside input:not([type])").last
    campo.fill("Mi prueba")
    campo.press("Enter")
    pagina.wait_for_timeout(1500)
    abrir(pagina, "/busquedas-guardadas")
    expect(pagina.get_by_role("heading", name="Mi prueba")).to_be_visible()
    assert "year_min=2018" in pagina.get_by_role("link", name="Abrir").get_attribute("href")
    pagina.get_by_role("button", name="Eliminar").click()
    expect(pagina.get_by_text("Aún no tienes búsquedas guardadas")).to_be_visible()


def test_alert_preferences_persist_and_raise_a_notification(pagina) -> None:
    entrar(pagina)
    abrir(pagina, "/preferencias")
    expect(pagina.get_by_text("Avisos en este móvil")).to_be_visible()
    pagina.get_by_label("Margen neto mínimo (€)").fill("100")
    pagina.get_by_role("button", name="Guardar preferencias").click()
    expect(pagina.get_by_text("Preferencias guardadas")).to_be_visible()
    pagina.reload()
    expect(pagina.get_by_label("Margen neto mínimo (€)")).to_have_value("100")
    pagina.get_by_role("button", name="Buscar coincidencias ahora").click()
    expect(pagina.get_by_text(re.compile(r"cumplen tus criterios y [1-9]"))).to_be_visible()


def test_region_is_chosen_and_remembered(pagina) -> None:
    abrir(pagina, "/?region=EU")
    comunidad = pagina.get_by_label("Mi comunidad autónoma").first
    otra = comunidad.locator("option").nth(1).get_attribute("value")
    comunidad.select_option(otra)
    pagina.wait_for_load_state("networkidle")
    pagina.reload()
    expect(pagina.get_by_label("Mi comunidad autónoma").first).to_have_value(otra)


def test_listing_explains_its_price(pagina) -> None:
    abrir(pagina, f"/listings/{oportunidad()}")
    for titulo in ("Precio máximo de compra", "Cuánto fiarte de este precio"):
        expect(pagina.get_by_text(titulo)).to_be_visible()
    pagina.get_by_role("button", name=re.compile("con qué coches")).click()
    expect(pagina.get_by_role("link", name=re.compile("Skoda Octavia")).first).to_be_visible()
    ganar = pagina.get_by_label("Quiero ganar (€)")
    antes = pagina.locator("body").inner_text()
    ganar.fill("5000")
    expect(pagina.locator("body")).not_to_have_text(antes)


def test_valuation_form_answers(pagina) -> None:
    abrir(pagina, "/valorar")
    pagina.get_by_label("Marca").select_option("Skoda")
    pagina.get_by_label("Modelo").select_option("Octavia")
    pagina.get_by_label("Año de matriculación").fill("2020")
    pagina.get_by_label("Kilómetros").fill("65000")
    pagina.get_by_label("Combustible").select_option("diesel")
    pagina.get_by_role("button", name="Valorar").click()
    expect(pagina.get_by_text("Precio máximo de compra")).to_be_visible()


def test_unknown_page_says_so(servidores) -> None:
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(f"{WEB}/no-existe", timeout=60)
    assert error.value.code == 404
