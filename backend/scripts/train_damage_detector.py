"""Entrena el detector de daños de carrocería con fotos de anuncios etiquetadas a ojo.

Uso, desde `backend/`: python scripts/train_damage_detector.py --cache CARPETA [--export]
CARPETA es la de `train_photo_value.py`: tiene los vectores CLIP de las fotos. Las etiquetas
están en `damage_labels.json`: anuncio -> número de foto -> 1 daño, 0 sano, -1 dudoso (no
se usa). Mide con validación cruzada: ningún coche se puntúa con un modelo que lo haya
visto. Con --export escribe `app/services/damage_weights.npz`; después hay que cambiar
`MODEL_VERSION` en `vision.py` y `PHOTO_VALUE_VERSION` para que se repita el análisis.
"""

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.services.vision import _SCENES, DAMAGE_WEIGHTS_PATH, load_label_vectors

_FOLDS = 5
_RANDOM_PHOTOS = 12_000  # fotos sin mirar, que casi siempre son sanas
_SCALE = 10.0  # los vectores miden 1: sin escalar, la regularización pesaría demasiado
_STEPS = 60


def load(cache: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Vectores de las fotos exteriores, coche de cada una y etiqueta (-2 = sin mirar)."""
    listings = json.loads((cache / "listado.json").read_text(encoding="utf-8"))
    labels = json.loads(Path(__file__).with_name("damage_labels.json").read_text("utf-8"))
    vectors, cars, marks = [], [], []
    for item in listings:
        path = cache / "emb" / f"{item['id']}.npz"
        if not path.exists():
            continue
        with np.load(path) as data:
            photos, numbers = data["v"].astype(np.float32), data["n"]
        if not len(photos):
            continue
        # El mismo coche se anuncia en varias ciudades: tiene que contar como uno.
        car = repr([item[k] for k in ("brand", "model", "year", "mileage", "country")])
        if not item["mileage"] or item["mileage"] % 1000 == 0:
            car = str(item["id"])
        known = labels.get(str(item["id"]), {})
        vectors.append(photos)
        cars += [car] * len(photos)
        marks += [known.get(str(n), -2) for n in numbers]
    x = np.concatenate(vectors)
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    exterior = (x @ load_label_vectors()["scenes"].T).argmax(1) == list(_SCENES).index("exterior")
    # Las etiquetadas entrenan aunque la escena no saliera exterior; las demás no hacen falta.
    keep = exterior | (np.array(marks) != -2)
    return x[keep], np.array(cars)[keep], np.where(exterior, marks, np.array(marks) - 10)[keep]


def fit(x: np.ndarray, cars: np.ndarray, marks: np.ndarray, seed: int = 0) -> np.ndarray:
    """Regresión logística; la mitad del peso es de los daños y la otra, de los sanos."""
    damaged, clean = np.where(marks == 1)[0], np.where(marks == 0)[0]
    unseen = np.random.default_rng(seed).permutation(np.where(marks == -2)[0])[:_RANDOM_PHOTOS]
    unseen = unseen[~np.isin(cars[unseen], cars[damaged])]
    rows = np.concatenate([damaged, clean, unseen])
    target = np.zeros(len(rows))
    target[: len(damaged)] = 1
    weight = 200 * np.concatenate(
        [np.full(len(group), share / len(group)) for group, share in ((damaged, 1), (clean, 0.5), (unseen, 0.5))]
    )
    design = np.c_[x[rows] * _SCALE, np.ones(len(rows))]
    ridge = np.eye(design.shape[1])
    ridge[-1, -1] = 1e-6
    beta = np.zeros(design.shape[1])
    for _ in range(_STEPS):
        p = 1 / (1 + np.exp(-design @ beta))
        gradient = design.T @ (weight * (p - target)) + ridge @ beta
        step = np.linalg.solve((design * (weight * p * (1 - p))[:, None]).T @ design + ridge, gradient)
        beta -= step
        if abs(step).max() < 1e-5:
            break
    beta[:-1] *= _SCALE
    return beta


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--export", action="store_true")
    args = parser.parse_args()

    x, cars, raw = load(args.cache)
    exterior, marks = raw >= -2, np.where(raw < -2, raw + 10, raw)
    fold = np.array([int(hashlib.md5(car.encode()).hexdigest(), 16) % _FOLDS for car in cars])
    score = np.empty(len(x))
    for part in range(_FOLDS):
        beta = fit(x[fold != part], cars[fold != part], marks[fold != part])
        score[fold == part] = x[fold == part] @ beta[:-1] + beta[-1]

    damaged = set(cars[marks == 1])
    doubtful = set(cars[marks == -1]) - damaged
    print(f"{len(set(cars))} coches, {len(damaged)} con daño, {len(doubtful)} dudosos")

    def report(name: str, photos: np.ndarray, minimum: int) -> None:
        counts = Counter(cars[exterior & photos])
        flagged = {car for car, n in counts.items() if n >= minimum}
        print(
            f"{name}: {len(flagged & damaged)} con daño, {len(flagged & doubtful)} dudosos, "
            f"{len(flagged - damaged - doubtful)} falsas alarmas"
        )

    similarity = 100 * x @ load_label_vectors()["exterior"].T
    generic = 1 / (1 + np.exp(1 - (similarity[:, 1:].max(1) - similarity[:, 0])))
    report("CLIP sin entrenar, 0,80 en dos fotos", generic >= 0.8, 2)
    for probability in (0.8, 0.7, 0.6, 0.5, 0.4, 0.3):
        report(f"Entrenado, {probability} en una foto", 1 / (1 + np.exp(-score)) >= probability, 1)

    if args.export:
        beta = fit(x, cars, marks).astype(np.float32)
        np.savez(DAMAGE_WEIGHTS_PATH, weights=beta[:-1], bias=beta[-1])
        print(f"Pesos escritos en {DAMAGE_WEIGHTS_PATH}")


if __name__ == "__main__":
    main()
