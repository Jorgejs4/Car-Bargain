"""Separa los pesos del modelo de fotos en un archivo aparte.

Así onnxruntime los lee directamente del disco en vez de copiarlos a la memoria:
el worker gana unos 85 MB. El resultado es idéntico. Lo ejecuta el Dockerfile;
necesita el paquete `onnx`, que no hace falta en el servidor.

Uso: python backend/scripts/split_vision_model.py modelo.onnx
"""

import sys
from pathlib import Path

import onnx


def main(path: Path) -> None:
    weights = path.with_suffix(".bin")
    weights.unlink(missing_ok=True)  # onnx añade al final si el archivo ya existe
    onnx.save_model(
        onnx.load(path),
        path,
        save_as_external_data=True,
        all_tensors_to_one_file=True,
        location=weights.name,
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
