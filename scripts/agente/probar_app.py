"""Prueba la web como un usuario, en móvil y ordenador, y solo cuenta lo que falla.

Uso: python scripts/agente/probar_app.py [--web URL] [--salida DIR]
Solo lee: bloquea todo lo que no sea GET, salvo /valuation (que no guarda nada).
Las páginas se descubren en frontend/app, así que una nueva se prueba sola.
Deja un mosaico por dispositivo: hay que mirarlo, las reglas no ven todo lo que está feo.
"""
import argparse
import json
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from comun import RAIZ, WEB, api_url, get, mosaico, navegador
from playwright.sync_api import sync_playwright

a = argparse.ArgumentParser()
a.add_argument("--web", default=WEB)
a.add_argument("--salida", type=Path)
args = a.parse_args()
salida = args.salida or Path(tempfile.mkdtemp(prefix="prueba-"))
salida.mkdir(parents=True, exist_ok=True)


def rutas() -> list[str]:
    """Rutas fijas de Next y, en las dinámicas, el primer anuncio que dé la API."""
    datos = json.loads(get(f"{api_url()}/api/v1/listings?region=EU&only_opportunities=true&page_size=1")[1])["items"]
    ids = {}
    if datos:
        detalle = json.loads(get(f"{api_url()}/api/v1/listings/{datos[0]['id']}")[1])
        ids = {"listings": datos[0]["id"], "vehicles": (detalle.get("vehicle") or {}).get("id")}
    resultado = []
    for pagina in sorted((RAIZ / "frontend/app").rglob("page.tsx")):
        partes = list(pagina.parent.relative_to(RAIZ / "frontend/app").parts)
        if "[id]" in partes:
            ident = ids.get(partes[0])
            if not ident:
                print(f"sin probar /{'/'.join(partes)}: la API no da un id")
                continue
            partes = [str(ident) if x == "[id]" else x for x in partes]
        resultado.append("/" + "/".join(partes))
    return resultado


GRIS = '<svg xmlns="http://www.w3.org/2000/svg" width="4" height="3"><rect width="4" height="3" fill="#bbb"/></svg>'


def solo_lectura(route):
    pet = route.request
    if pet.resource_type == "image" and urlsplit(pet.url).netloc != urlsplit(args.web).netloc:
        # Las fotos de los portales no cargan en el contenedor (y no hace falta pedirlas):
        # un hueco gris deja la página como la vería el usuario y se sabe qué tamaño pide.
        route.fulfill(content_type="image/svg+xml", body=GRIS)
    elif pet.method in ("GET", "HEAD", "OPTIONS") or "/valuation" in pet.url:
        route.continue_()
    else:
        route.abort()


def abrir(pagina, ruta):
    r = pagina.goto(args.web + ruta, wait_until="domcontentloaded", timeout=45000)
    try:
        pagina.wait_for_load_state("networkidle", timeout=10000)
    except Exception:
        pass
    return r


fallos: list[str] = []
hosts_propios = {urlsplit(args.web).netloc, urlsplit(api_url()).netloc}
with sync_playwright() as p:
    nav = navegador(p)
    lista = rutas()
    for nombre, opciones in (("movil", p.devices["iPhone 13"]), ("ordenador", {"viewport": {"width": 1280, "height": 900}})):
        ctx = nav.new_context(**opciones)
        ctx.route("**/*", solo_lectura)
        pagina = ctx.new_page()
        errores: list[str] = []
        pagina.on("console", lambda m: m.type == "error" and "Failed to load resource" not in m.text and errores.append(m.text[:150]))
        pagina.on("pageerror", lambda e: errores.append(str(e)[:150]))
        pagina.on(
            "response",
            lambda r: r.status >= 400 and urlsplit(r.url).netloc in hosts_propios and "/_next/image" not in r.url
            and errores.append(f"{r.status} {urlsplit(r.url).path}"),
        )
        fotos = []
        for ruta in lista:
            errores.clear()
            try:
                r = abrir(pagina, ruta)
                ancho = pagina.evaluate("document.documentElement.scrollWidth")
                ventana = pagina.viewport_size["width"]
                texto = pagina.inner_text("body")
                if not r or r.status >= 400:
                    errores.append(f"respuesta {r.status if r else '?'}")
                if ancho > ventana + 1:
                    errores.append(f"se sale de la pantalla: {ancho}px de {ventana}")
                if len(texto.strip()) < 80 or "Application error" in texto:
                    errores.append("página vacía o rota")
                # Por el tamaño que pide la URL: así funciona aunque la foto no cargue aquí.
                grandes = pagina.evaluate(
                    "[...document.images].filter(i => { if (!i.currentSrc) return false; const u = decodeURIComponent(i.currentSrc);"
                    r" const m = u.match(/[\/=](\d{3,4})x\d{3,4}/); const w = (+new URL(u, location).searchParams.get('w')) || (m && +m[1]);"
                    " return i.clientWidth && w > 600 && w > 3 * i.clientWidth * devicePixelRatio }).length"
                )
                if grandes:
                    errores.append(f"{grandes} fotos mucho más grandes que su hueco")
                foto = salida / f"{nombre}{ruta.replace('/', '_') or '_inicio'}.png"
                pagina.screenshot(path=foto, full_page=True)
                fotos.append((ruta, foto))
            except Exception as e:
                errores.append(str(e).splitlines()[0][:150])
            fallos += [f"{nombre} {ruta}: {x}" for x in dict.fromkeys(errores)]

        # Recorrido: filtrar, abrir un anuncio y volver sin perder los filtros.
        try:
            abrir(pagina, "/?region=EU&year_min=2018")
            pagina.locator("a[href*='/listings/']").first.click()
            pagina.wait_for_url("**/listings/**", timeout=20000)
            pagina.get_by_role("link", name="Volver a oportunidades").click()
            pagina.wait_for_url(lambda u: "/listings/" not in u, timeout=20000)
            if "year_min=2018" not in pagina.url:
                fallos.append(f"{nombre} volver desde un anuncio: pierde los filtros")
        except Exception as e:
            fallos.append(f"{nombre} recorrido filtrar→anuncio→volver: {str(e).splitlines()[0][:150]}")
        # Recorrido móvil: tras «Ver resultados» la lista debe verse desde arriba.
        if nombre == "movil":
            try:
                abrir(pagina, "/")
                boton = pagina.get_by_role("button", name="Ver resultados")
                if not boton.is_visible():
                    pagina.get_by_role("button", name="Filtros").first.click()
                boton.click()
                pagina.wait_for_timeout(1500)
                arriba = pagina.evaluate("document.querySelector(\"a[href*='/listings/']\")?.getBoundingClientRect().top")
                if arriba is None or arriba < -50:
                    fallos.append("movil «Ver resultados»: deja a media lista")
            except Exception as e:
                fallos.append(f"movil «Ver resultados»: {str(e).splitlines()[0][:150]}")

        ancho, alto, columnas = (260, 800, 6) if nombre == "movil" else (360, 600, 4)
        print(f"{nombre}: {len(fotos)}/{len(lista)} páginas · mosaico {mosaico(fotos, salida / f'mosaico-{nombre}.png', ancho, alto, columnas)}")
        ctx.close()

print(f"{len(fallos)} fallos" + "".join(f"\n- {f}" for f in fallos))
print(f"capturas sueltas en {salida}")
