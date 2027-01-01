"""Falla si un cambio toca código del producto y no trae ninguna prueba.

Uso: python scripts/exigir_pruebas.py [base]
Excepción, cuando de verdad no hay nada que probar (estilos, textos): una línea
«Sin pruebas: motivo» en el mensaje de un commit o en la descripción de la PR.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
CODIGO = re.compile(
    r"^(backend/(app|workers|scrapers|migrations)/.*\.py|frontend/(app|components|lib)/.*\.(ts|tsx))$"
)
PRUEBA = re.compile(r"^(backend/tests/|e2e/).*\.py$")
EXCEPCION = re.compile(r"^\s*sin pruebas:\s*\S+", re.IGNORECASE | re.MULTILINE)


def _git(*orden: str) -> str:
    return subprocess.run(["git", *orden], cwd=RAIZ, capture_output=True, text=True, check=True).stdout


def cambiados(base: str, con_locales: bool = False) -> list[str]:
    """Ficheros que cambian respecto a la base (y, en local, lo aún sin commit)."""
    ficheros = _git("diff", "--name-only", f"{base}...HEAD").split()
    if con_locales:
        ficheros += _git("diff", "--name-only", "HEAD").split()
        ficheros += _git("ls-files", "--others", "--exclude-standard").split()
    return sorted(set(ficheros))


def sin_pruebas(ficheros: list[str], base: str, descripcion: str = "") -> list[str]:
    codigo = [f for f in ficheros if CODIGO.match(f)]
    if not codigo or any(PRUEBA.match(f) for f in ficheros):
        return []
    if EXCEPCION.search(descripcion) or EXCEPCION.search(_git("log", "--format=%B", f"{base}..HEAD")):
        return []
    return [f"cambia {len(codigo)} fichero(s) ({', '.join(codigo[:3])}…) sin añadir ni tocar pruebas"]


if __name__ == "__main__":
    base = sys.argv[1] if len(sys.argv) > 1 else "origin/main"
    fallos = sin_pruebas(cambiados(base), base, os.environ.get("PR_BODY", ""))
    print("\n".join(fallos) or "cambios con pruebas")
    raise SystemExit(1 if fallos else 0)
