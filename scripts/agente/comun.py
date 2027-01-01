"""Lo que comparten las herramientas del agente. Salida corta: cada línea cuesta tokens."""
import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
WEB = "https://car-bargains-frontend.vercel.app"
REPO = "jorgejs4/car-bargain"
CHROMIUM = "/opt/pw-browsers/chromium"


def api_url() -> str:
    """La misma URL que usa el frontend, para no tenerla escrita dos veces."""
    if os.environ.get("CARBARGAINS_API"):  # las pruebas en local
        return os.environ["CARBARGAINS_API"]
    codigo = (RAIZ / "frontend/lib/api.ts").read_text(encoding="utf-8")
    return re.search(r'CANONICAL_API_BASE_URL\s*=\s*"([^"]+)"', codigo).group(1)


def get(url: str, timeout: int = 30) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:  # red caída, DNS, tiempo agotado
        return 0, str(e)


def gh(ruta: str) -> dict:
    return json.loads(subprocess.check_output(["gh", "api", f"repos/{REPO}/{ruta}"], text=True))


def navegador(p):
    return p.chromium.launch(executable_path=CHROMIUM if Path(CHROMIUM).exists() else None)


def mosaico(capturas: list[tuple[str, Path]], destino: Path, ancho: int, alto_max: int = 1600, columnas: int = 5) -> Path:
    """Junta las capturas en una sola imagen rotulada: se revisa todo mirando un archivo."""
    from PIL import Image, ImageDraw

    celdas = []
    for nombre, ruta in capturas:
        img = Image.open(ruta).convert("RGB")
        img = img.resize((ancho, max(1, round(img.height * ancho / img.width))))
        celdas.append((nombre, img.crop((0, 0, ancho, min(img.height, alto_max)))))
    filas = [celdas[i : i + columnas] for i in range(0, len(celdas), columnas)]
    altos = [max(i.height for _, i in f) + 18 for f in filas]
    hoja = Image.new("RGB", (columnas * (ancho + 8), sum(altos)), "#888")
    dibujo = ImageDraw.Draw(hoja)
    y = 0
    for fila, alto in zip(filas, altos):
        for x, (nombre, img) in enumerate(fila):
            dibujo.rectangle([x * (ancho + 8), y, x * (ancho + 8) + ancho, y + 17], fill="#000")
            dibujo.text((x * (ancho + 8) + 3, y + 3), nombre[:45], fill="#fff")
            hoja.paste(img, (x * (ancho + 8), y + 18))
        y += alto
    hoja.save(destino)
    return destino
