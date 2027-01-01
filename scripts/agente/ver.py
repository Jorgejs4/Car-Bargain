"""Abre una o varias webs y devuelve solo lo necesario, sin capturar paso a paso.

Uso: python scripts/agente/ver.py URL [URL...] [--sel CSS] [--max 1500] [--foto] [--movil]
  --sel   solo el texto de los elementos que encajen
  --max   caracteres por página
  --foto  además, un mosaico con todas las páginas en una sola imagen
No sirve para saltarse bloqueos: si un portal responde 403 o un captcha, se informa y ya está.
"""
import argparse
import re
import tempfile
from pathlib import Path

from comun import mosaico, navegador
from playwright.sync_api import sync_playwright

a = argparse.ArgumentParser()
a.add_argument("urls", nargs="+")
a.add_argument("--sel")
a.add_argument("--max", type=int, default=1500)
a.add_argument("--foto", action="store_true")
a.add_argument("--movil", action="store_true")
args = a.parse_args()

salida = Path(tempfile.mkdtemp(prefix="ver-"))
fotos = []
with sync_playwright() as p:
    ctx = navegador(p).new_context(**(p.devices["iPhone 13"] if args.movil else {"viewport": {"width": 1280, "height": 900}}))
    for n, url in enumerate(args.urls):
        pagina = ctx.new_page()
        try:
            r = pagina.goto(url, wait_until="domcontentloaded", timeout=30000)
            try:
                pagina.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass
            if args.sel:
                texto = "\n".join(pagina.locator(args.sel).all_inner_texts())
            else:
                texto = pagina.inner_text("body")
            texto = re.sub(r"\s*\n\s*", "\n", texto).strip()
            resto = len(texto) - args.max
            print(f"## {r.status if r else '?'} {url}\n{texto[: args.max]}" + (f"\n[+{resto} caracteres]" if resto > 0 else ""))
            if args.foto:
                ruta = salida / f"{n}.png"
                pagina.screenshot(path=ruta, full_page=True)
                fotos.append((url.split("//")[-1], ruta))
        except Exception as e:
            print(f"## ERROR {url}: {str(e).splitlines()[0]}")
        pagina.close()
if fotos:
    print("mosaico:", mosaico(fotos, salida / "mosaico.png", 300))
