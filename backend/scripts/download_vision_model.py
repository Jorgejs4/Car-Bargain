"""Descarga el modelo de fotos (91 MB) y comprueba que es el esperado.

Uso: python backend/scripts/download_vision_model.py [destino]
"""

import hashlib
import sys
import urllib.request
from pathlib import Path

URL = (
    "https://github.com/Jorgejs4/Car-Bargain/releases/download/"
    "cv-model-v3/clip-vit-b32-int8.onnx"
)
SHA256 = "1d394685fe00f59a90cbbf8be0bc67572ea4dcc944828c510d3b6c7b7630973a"


def main(target: Path) -> None:
    with urllib.request.urlopen(URL, timeout=120) as response:
        body = response.read()
    found = hashlib.sha256(body).hexdigest()
    if found != SHA256:
        raise SystemExit(f"El modelo descargado no es el esperado: {found}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(body)
    print(f"Modelo guardado en {target}")


if __name__ == "__main__":
    default = Path(__file__).resolve().parents[1] / "cv_model" / "clip-vit-b32-int8.onnx"
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else default)
