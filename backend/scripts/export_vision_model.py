"""Genera el modelo ligero y los vectores de las descripciones (solo en el PC).

Necesita: pip install torch open_clip_torch onnx onnxruntime
Uso, desde `backend/`: python scripts/export_vision_model.py [--labels-only]

Tras exportar el modelo hay que subirlo a una versión nueva de GitHub y cambiar la
dirección y el SHA256 en `download_vision_model.py` y `MODEL_VERSION` en `vision.py`.
"""

import argparse
import sys
import tempfile
from pathlib import Path

import numpy as np
import open_clip
import torch

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.services.vision import _LABELS_PATH, label_prompts


class ImageEncoder(torch.nn.Module):
    def __init__(self, model) -> None:
        super().__init__()
        self.model = model

    def forward(self, x):
        return self.model.encode_image(x)


def export_labels(model) -> None:
    tokenizer = open_clip.get_tokenizer("ViT-B-32")
    groups = {}
    with torch.no_grad():
        for group, prompts in label_prompts().items():
            vectors = []
            for texts in prompts.values():
                features = model.encode_text(tokenizer(texts))
                mean = (features / features.norm(dim=-1, keepdim=True)).mean(0)
                vectors.append((mean / mean.norm()).numpy())
            groups[group] = np.stack(vectors)
    np.savez(_LABELS_PATH, prompts=np.array(repr(label_prompts())), **groups)


def export_model(model, target: Path) -> None:
    from onnxruntime.quantization import QuantType, quantize_dynamic

    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        full = Path(folder) / "clip.onnx"
        torch.onnx.export(
            ImageEncoder(model), torch.randn(1, 3, 224, 224), str(full),
            input_names=["x"], output_names=["e"], opset_version=17, dynamo=False,
        )
        quantize_dynamic(
            full, target, weight_type=QuantType.QUInt8, op_types_to_quantize=["MatMul", "Gemm"]
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--labels-only", action="store_true")
    options = parser.parse_args()
    # Estos pesos se entrenaron con QuickGELU: sin indicarlo clasifican bastante peor.
    clip = open_clip.create_model(
        "ViT-B-32", pretrained="laion400m_e32", force_quick_gelu=True
    ).eval()
    export_labels(clip)
    if not options.labels_only:
        export_model(clip, BACKEND / "cv_model" / "clip-vit-b32-int8.onnx")
