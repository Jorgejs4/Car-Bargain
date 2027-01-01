import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import exigir_pruebas


@pytest.mark.parametrize(
    ("ficheros", "texto", "falla"),
    [
        (["backend/app/services/ingest.py"], "", True),
        (["frontend/components/ui.tsx", "README.md"], "", True),
        (["backend/app/services/ingest.py", "backend/tests/test_ingest.py"], "", False),
        (["frontend/lib/api.ts", "e2e/test_web.py"], "", False),
        (["frontend/components/ui.tsx"], "Sin pruebas: solo cambia un color", False),
        (["frontend/components/ui.tsx"], "Sin pruebas:", True),
        (["docs/SCRAPERS.md"], "", False),
    ],
)
def test_product_code_needs_tests(monkeypatch, ficheros, texto, falla) -> None:
    monkeypatch.setattr(exigir_pruebas, "_git", lambda *orden: "")
    assert bool(exigir_pruebas.sin_pruebas(ficheros, "origin/main", texto)) is falla
