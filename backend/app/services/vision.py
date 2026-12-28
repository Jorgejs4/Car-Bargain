"""Motor de detección de daños visuales: CLIP zero-shot en ONNX de 8 bits.

No es el modelo principal de valoración (invariante del dominio): sus salidas
alimentan `photo_analyses`, `photo_signals` y el Risk Score, nunca el precio.

El servidor solo ejecuta la parte que mira la foto. Los vectores de las
descripciones de abajo están ya calculados en `vision_labels.npz`; si cambias una
descripción, regenéralos con `scripts/export_vision_model.py`.

`onnxruntime` y `pillow` se importan de forma perezosa: sin ellos, o sin el
archivo del modelo, `images.analyze` degrada con `cv_unavailable`.
"""

import gc
import logging
import math
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.schemas.photo_analysis import PhotoAnalysisResult

logger = logging.getLogger(__name__)

MODEL_VERSION = "open_clip/ViT-B-32:laion400m_e32/int8-v5"
_LABELS_PATH = Path(__file__).with_name("vision_labels.npz")
# Pesos del detector de carrocería (`scripts/train_damage_detector.py`).
DAMAGE_WEIGHTS_PATH = Path(__file__).with_name("damage_weights.npz")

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
    """El motor CV no está disponible (faltan dependencias o el archivo del modelo)."""


def label_prompts() -> dict[str, dict[str, list[str]]]:
    """Descripciones por grupo, en el orden de `vision_labels.npz`."""
    return {"scenes": _SCENES, "exterior": _EXTERIOR, "interior": _INTERIOR}


def load_label_vectors() -> dict[str, np.ndarray]:
    """Vectores de las categorías; falla si no corresponden a las descripciones actuales."""
    with np.load(_LABELS_PATH) as data:
        if str(data["prompts"]) != repr(label_prompts()):
            raise ValueError("vision_labels.npz no corresponde a las descripciones de vision.py")
        return {group: data[group] for group in label_prompts()}


# Normalización con la que se entrenó CLIP.
_MEAN = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
_STD = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)
_SIDE = 224


class VisionAnalyzer:
    """Clasificador zero-shot por fotografía usando CLIP."""

    model_version = MODEL_VERSION

    def __init__(self, model_path: str | Path | None = None) -> None:
        from app.core.config import settings

        path = Path(model_path or settings.cv_model_path)
        if not path.is_file():
            raise VisionUnavailableError(f"No existe el modelo {path}")
        try:
            import onnxruntime  # type: ignore[import-not-found]
            import PIL.Image  # noqa: F401  # type: ignore[import-not-found]
        except ImportError as exc:
            raise VisionUnavailableError(
                "Faltan onnxruntime o pillow (pip install -r requirements-cv.txt)"
            ) from exc

        # Un hilo y sin reserva de memoria: el worker tiene 0,2 vCPU y 512 MB.
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 1
        options.enable_cpu_mem_arena = False
        # Sin esto copia los pesos a la memoria aunque pueda leerlos del disco
        # (`scripts/split_vision_model.py`). Cuesta un 13 % más por foto.
        options.add_session_config_entry("session.disable_prepacking", "1")
        self._session = onnxruntime.InferenceSession(
            str(path), options, providers=["CPUExecutionProvider"]
        )
        self._last_image: tuple | None = None
        vectors = load_label_vectors()
        self._scenes = (list(_SCENES), vectors["scenes"])
        self._exterior = (list(_EXTERIOR), vectors["exterior"])
        self._interior = (list(_INTERIOR), vectors["interior"])
        with np.load(DAMAGE_WEIGHTS_PATH) as data:
            self._damage = (data["weights"], data["bias"])
        logger.info("VisionAnalyzer listo: %s", self.model_version)

    @staticmethod
    def _pixels(image_path: str) -> np.ndarray:
        """Lado corto a 224, recorte central y normalización."""
        from PIL import Image

        with Image.open(image_path) as source:
            image = source.convert("RGB")
        scale = _SIDE / min(image.size)
        width, height = (max(_SIDE, round(side * scale)) for side in image.size)
        left, top = (width - _SIDE) // 2, (height - _SIDE) // 2
        image = image.resize((width, height), Image.Resampling.BICUBIC).crop(
            (left, top, left + _SIDE, top + _SIDE)
        )
        pixels = (np.asarray(image, dtype=np.float32) / 255 - _MEAN) / _STD
        return pixels.transpose(2, 0, 1)[None]

    def _encode_image(self, image_path: str) -> np.ndarray:
        # Escena y estado se piden seguidos para la misma foto: se codifica una vez.
        if self._last_image and self._last_image[0] == image_path:
            return self._last_image[1]
        features = self._session.run(None, {"x": self._pixels(image_path)})[0][0]
        features = features / np.linalg.norm(features)
        self._last_image = (image_path, features)
        return features

    def encode(self, image_path: str) -> np.ndarray:
        """Vector CLIP de la foto, de longitud 1."""
        return self._encode_image(image_path)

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
        """Estado de la carrocería en una foto exterior.

        Si hay daño lo deciden los dos detectores entrenados, el de roces y el de choques:
        vale el que esté más seguro. Las descripciones solo le ponen nombre.
        """
        weights, bias = self._damage
        score = float((weights @ self._encode_image(image_path) + bias).max())
        probability = 1 / (1 + math.exp(-score))
        label = CLEAN
        if probability >= 0.5:
            scores = self._scores(image_path, self._exterior)
            label = max((name for name in scores if name != CLEAN), key=scores.__getitem__)
        return PhotoAnalysisResult(
            label=label,
            probability=max(probability, 1 - probability),
            model_version=self.model_version,
        )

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


def release_vision_analyzer() -> None:
    """Suelta el modelo de la memoria; se vuelve a cargar cuando haga falta."""
    if _cached_analyzer.cache_info().currsize:
        _cached_analyzer.cache_clear()
        gc.collect()


def analyze_image_file(analyzer: VisionAnalyzer, image_path: str) -> PhotoAnalysisResult:
    """Clasifica un archivo de imagen existente; falla limpio si no existe."""
    if not Path(image_path).exists():
        raise FileNotFoundError(f"Imagen no encontrada: {image_path}")
    return analyzer.classify(image_path)
