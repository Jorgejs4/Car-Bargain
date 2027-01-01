"""Levanta API y web en local, con datos sembrados, para probarlas como un usuario.

Necesita PostgreSQL y Redis en marcha, `npm ci` en frontend/ y Playwright.
Nunca toca producción.
"""

import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

RAIZ = Path(__file__).resolve().parents[1]
API, WEB = "http://127.0.0.1:8765", "http://localhost:3765"

os.environ["DATABASE_URL"] = os.environ.get(
    "E2E_DATABASE_URL",
    "postgresql+psycopg://carbargains:carbargains@localhost:5432/carbargains_e2e",
)
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/1")
os.environ.update(
    ENVIRONMENT="test",
    GOOGLE_CLIENT_ID="",
    CORS_ORIGINS=f'["{WEB}"]',
    NEXT_PUBLIC_API_URL=API,
    NEXT_TELEMETRY_DISABLED="1",
)


def _crear_base() -> None:
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    url = make_url(os.environ["DATABASE_URL"])
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        if not conn.execute(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": url.database}).scalar():
            conn.execute(text(f'CREATE DATABASE "{url.database}"'))
    admin.dispose()


def _libre(puerto: int) -> None:
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", puerto)) == 0:
            pytest.exit(f"el puerto {puerto} está ocupado: las pruebas hablarían con otro servidor")


def _esperar(url: str, proceso: subprocess.Popen, registro: Path) -> None:
    limite = time.time() + 120
    while time.time() < limite and proceso.poll() is None:
        try:
            urllib.request.urlopen(url, timeout=90)
            return
        except Exception:
            time.sleep(1)
    pytest.exit(f"{url} no arrancó:\n{registro.read_text()[-2000:]}")


@pytest.fixture(scope="session")
def servidores(tmp_path_factory):
    _libre(8765)
    _libre(3765)
    _crear_base()
    subprocess.run([sys.executable, str(RAIZ / "e2e/sembrar.py")], check=True, capture_output=True, timeout=120)
    salida = tmp_path_factory.mktemp("servidores")
    npx = "npx.cmd" if os.name == "nt" else "npx"
    ordenes = [
        ([sys.executable, "-m", "uvicorn", "app.main:app", "--port", "8765"], RAIZ / "backend", f"{API}/health"),
        # `next dev`: es el único modo en el que la web puede apuntar a una API local.
        ([npx, "next", "dev", "--port", "3765"], RAIZ / "frontend", WEB),
    ]
    procesos = []
    try:
        for i, (orden, carpeta, url) in enumerate(ordenes):
            registro = salida / f"{i}.log"
            procesos.append(subprocess.Popen(
                orden, cwd=carpeta, stdout=registro.open("w"), stderr=subprocess.STDOUT,
                start_new_session=os.name != "nt",
            ))
            _esperar(url, procesos[-1], registro)
        yield
    finally:
        for p in procesos:
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
            else:
                os.killpg(p.pid, signal.SIGTERM)
            p.wait(timeout=20)


@pytest.fixture(scope="session")
def navegador(servidores):
    with sync_playwright() as p:
        ejecutable = Path("/opt/pw-browsers/chromium")
        nav = p.chromium.launch(executable_path=str(ejecutable) if ejecutable.exists() else None)
        yield nav
        nav.close()


@pytest.fixture()
def pagina(navegador):
    contexto = navegador.new_context(viewport={"width": 1280, "height": 900})
    contexto.set_default_timeout(45000)  # `next dev` compila cada ruta la primera vez
    page = contexto.new_page()
    errores: list[str] = []
    page.on("pageerror", lambda e: errores.append(str(e)[:200]))
    yield page
    contexto.close()
    assert not errores, errores
