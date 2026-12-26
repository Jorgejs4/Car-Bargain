"""Motor de detección de daños visuales: CLIP zero-shot (open_clip + torch CPU).

No es el modelo principal de valoración (invariante del dominio): sus salidas
alimentan `photo_analyses`, `condition_signals`/`photo_signals` y el Risk Score.

Las dependencias (`torch`, `open_clip_torch`, `pillow`) se importan de forma
perezosa para no engordar el entorno base; si no están instaladas, la tarea
`images.analyze` degrada con `cv_unavailable` sin romper el pipeline.
"""

import logging
import math
from functools import lru_cache
from pathlib import Path

from app.schemas.photo_analysis import PhotoAnalysisResult

logger = logging.getLogger(__name__)

CLEAN = "sin daños"
INTERIOR_CLEAN = "interior correcto"
INTERIOR_WORN = "interior desgastado"

# Varias descripciones por categoría: su media es más estable que una frase sola.
_SCENES = {
    "exterior": [
        "a photo of the outside of a car",
        "a car parked outdoors",
        "a close-up of a car body panel or bumper",
    ],
    "interior": [
        "a photo of a car interior",
        "a car dashboard and steering wheel",
        "car seats inside a car",
    ],
    "motor": ["a car engine bay under an open hood"],
    "otro": [
        "a car wheel close-up",
        "a document or text",
        "a logo or advertising banner",
        "an open car trunk",
    ],
}
_EXTERIOR = {
    CLEAN: [
        "a photo of a car in good condition",
        "a clean undamaged car body",
        "a shiny car with intact paint",
        "a used car for sale at a dealership",
    ],
    "abolladura": [
        "a photo of a dented car",
        "a crashed car with a deformed body panel",
        "a car with collision damage",
    ],
    "roces": [
        "a car with deep scratches on the paint",
        "a scraped car bumper with paint damage",
    ],
    "óxido": ["a rusty car", "rust and corrosion on a car body panel"],
    "cristal roto": ["a car with a broken window", "a cracked windshield"],
}
_INTERIOR = {
    INTERIOR_CLEAN: ["a clean car interior in good condition", "an intact car seat"],
    "tapicería dañada": ["a torn car seat", "a ripped car seat with exposed foam"],
    INTERIOR_WORN: ["a worn out steering wheel", "a heavily worn car interior"],
    "interior sucio": ["a dirty car interior with stains", "a filthy car seat"],
}
LABELS = list(_EXTERIOR)
INTERIOR_LABELS = list(_INTERIOR)

# Ventaja (coseno x 100) que un daño debe sacar a "en buen estado" para que sea
# tan probable como no. En 109 fotos exteriores reales sin golpes el máximo fue 1,1.
_DAMAGE_GAP = 1.0


def damage_verdict(scores: dict[str, float], clean_label: str) -> tuple[str, float]:
    """Etiqueta y probabilidad a partir del parecido de la foto con cada categoría.

    Se mide cuánto gana el daño más parecido a "en buen estado". Un softmax
    directo repartía el 100 % aunque ninguna descripción encajase y marcaba como
    dañadas la mayoría de las fotos normales.
    """
    damages = {label: score for label, score in scores.items() if label != clean_label}
    label = max(damages, key=damages.__getitem__)
    probability = 1 / (1 + math.exp(_DAMAGE_GAP - (damages[label] - scores[clean_label])))
    if probability < 0.5:
        return clean_label, 1 - probability
    return label, probability


class VisionUnavailableError(RuntimeError):
    """El motor CV no está disponible (torch/open_clip no instalados o error de carga)."""


class VisionAnalyzer:
    """Clasificador zero-shot por fotografía usando CLIP."""

    def __init__(
        self,
        *,
        model_name: str | None = None,
        pretrained: str | None = None,
        device: str | None = None,
    ) -> None:
        try:
            import open_clip  # type: ignore[import-not-found]
            import torch  # type: ignore[import-not-found]
        except ImportError as exc:
            raise VisionUnavailableError(
                "torch/open_clip no están instalados (pip install -r requirements-cv.txt)"
            ) from exc

        from app.core.config import settings

        self._model_name = model_name or settings.cv_model_name
        self._pretrained = pretrained or settings.cv_pretrained
        self.model_version = f"open_clip/{self._model_name}:{self._pretrained}/v2"
        self._last_image: tuple | None = None

        # Los pesos LAION-400M y OpenAI se entrenaron con QuickGELU. Sin indicarlo,
        # open_clip solo avisa y el modelo clasifica bastante peor.
        self._model, _, self._preprocess = open_clip.create_model_and_transforms(
            self._model_name,
            pretrained=self._pretrained,
            force_quick_gelu=self._pretrained.startswith(("laion400m", "openai")),
        )
        self._tokenizer = open_clip.get_tokenizer(self._model_name)
        self._device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self._model = self._model.to(self._device).eval()
        logger.info("VisionAnalyzer listo: %s en %s", self.model_version, self._device)

        self._scenes = self._encode_labels(_SCENES)
        self._exterior = self._encode_labels(_EXTERIOR)
        self._interior = self._encode_labels(_INTERIOR)

    def _encode_labels(self, prompts: dict[str, list[str]]):
        """Un vector normalizado por categoría: `(etiquetas, matriz)`."""
        import torch

        vectors = []
        with torch.no_grad():
            for texts in prompts.values():
                features = self._model.encode_text(self._tokenizer(texts).to(self._device))
                mean = (features / features.norm(dim=-1, keepdim=True)).mean(0)
                vectors.append(mean / mean.norm())
        return list(prompts), torch.stack(vectors)

    def _encode_image(self, image_path: str):
        import torch
        from PIL import Image

        # Escena y estado se piden seguidos para la misma foto: se codifica una vez.
        if self._last_image and self._last_image[0] == image_path:
            return self._last_image[1]
        with Image.open(image_path) as image:
            inputs = self._preprocess(image.convert("RGB")).unsqueeze(0).to(self._device)
        with torch.no_grad():
            features = self._model.encode_image(inputs)[0]
        features = features / features.norm()
        self._last_image = (image_path, features)
        return features

    def _scores(self, image_path: str, encoded) -> dict[str, float]:
        labels, matrix = encoded
        similarities = 100 * (matrix @ self._encode_image(image_path))
        return dict(zip(labels, similarities.tolist(), strict=True))

    def _result(self, scores: dict[str, float], clean_label: str) -> PhotoAnalysisResult:
        label, probability = damage_verdict(scores, clean_label)
        return PhotoAnalysisResult(
            label=label, probability=probability, model_version=self.model_version
        )

    def classify(self, image_path: str) -> PhotoAnalysisResult:
        """Estado de la carrocería en una foto exterior."""
        return self._result(self._scores(image_path, self._exterior), CLEAN)

    def classify_interior(self, image_path: str) -> PhotoAnalysisResult:
        """Estado de asientos, volante y salpicadero en una foto interior."""
        return self._result(self._scores(image_path, self._interior), INTERIOR_CLEAN)

    def classify_scene(self, image_path: str) -> tuple[str, float]:
        """Qué muestra la foto: exterior, interior, motor u otro."""
        scores = self._scores(image_path, self._scenes)
        scene = max(scores, key=scores.__getitem__)
        total = sum(math.exp(score) for score in scores.values())
        return scene, math.exp(scores[scene]) / total


@lru_cache(maxsize=1)
def _cached_analyzer() -> VisionAnalyzer:
    return VisionAnalyzer()


def get_vision_analyzer() -> VisionAnalyzer:
    """Devuelve el analyzer cacheado o lanza `VisionUnavailableError` si no puede cargarse."""
    try:
        return _cached_analyzer()
    except (VisionUnavailableError, ImportError) as exc:
        raise VisionUnavailableError(str(exc)) from exc


def analyze_image_file(analyzer: VisionAnalyzer, image_path: str) -> PhotoAnalysisResult:
    """Clasifica un archivo de imagen existente; falla limpio si no existe."""
    if not Path(image_path).exists():
        raise FileNotFoundError(f"Imagen no encontrada: {image_path}")
    return analyzer.classify(image_path)
