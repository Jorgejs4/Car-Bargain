"""Comprueba todo lo que toca un cambio con un solo comando y contando lo mínimo.

Uso: python scripts/verificar.py [--todo] [--base origin/main]
Mira qué carpetas han cambiado y lanza solo sus comprobaciones. Una línea por paso;
la salida completa solo aparece (recortada) en el que falla.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from exigir_pruebas import cambiados, sin_pruebas

RAIZ = Path(__file__).resolve().parents[1]
PY = sys.executable
NPM = shutil.which("npm") or "npm"

# (nombre, carpetas que lo activan, carpeta de trabajo, orden)
PASOS = [
    ("lint backend", ("backend/",), "backend", [PY, "-m", "ruff", "check", "app", "scrapers", "workers", "tests",]),
    ("pruebas backend", ("backend/",), "backend", [PY, "-m", "pytest", "tests", "-q", "--cov=app", "--cov=workers", "--cov=scrapers", "--cov-report=", "--cov-fail-under=90"]),
    ("lint web", ("frontend/",), "frontend", [NPM, "run", "lint"]),
    ("tipos web", ("frontend/",), "frontend", [NPM, "run", "typecheck"]),
    # Compilar antes de los recorridos: `next dev` deja tipos que ensucian la compilación.
    ("compilar web", ("frontend/",), "frontend", [NPM, "run", "build"]),
    ("recorridos web", ("frontend/", "backend/app/", "backend/workers/", "e2e/", "scripts/agente/"), ".", [PY, "-m", "pytest", "e2e", "-q"]),
]


def main() -> int:
    a = argparse.ArgumentParser()
    a.add_argument("--todo", action="store_true", help="todas las comprobaciones, haya cambiado lo que haya cambiado")
    a.add_argument("--base", default="origin/main")
    args = a.parse_args()

    ficheros = cambiados(args.base, con_locales=True)
    mal = 0
    for nombre, carpetas, donde, orden in PASOS:
        if not args.todo and not any(f.startswith(carpetas) for f in ficheros):
            continue
        inicio = time.time()
        r = subprocess.run(orden, cwd=RAIZ / donde, capture_output=True, text=True, errors="replace", env=os.environ)
        print(f"{'OK ' if r.returncode == 0 else 'MAL'} {nombre} ({time.time() - inicio:.0f} s)")
        if r.returncode:
            mal += 1
            lineas = (r.stdout + r.stderr).splitlines()
            claves = [x for x in lineas if x.startswith(("FAILED", "ERROR", "E  ")) or "error" in x.lower()]
            print("\n".join((claves or lineas)[-25:]))
    for aviso in sin_pruebas(ficheros, args.base):
        print(f"MAL sin pruebas: {aviso}")
        mal += 1
    print(f"{mal} comprobaciones fallan" if mal else "todo comprobado")
    return 1 if mal else 0


if __name__ == "__main__":
    raise SystemExit(main())
