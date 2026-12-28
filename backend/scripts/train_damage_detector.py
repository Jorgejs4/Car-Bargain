"""Entrena el detector de daños de carrocería con fotos de anuncios etiquetadas a ojo.

Uso, desde `backend/`:
    python scripts/train_damage_detector.py --cache CARPETA --crashes CARPETA [--export]
Son dos detectores y vale el que esté más seguro: uno aprende los roces y golpes de los
anuncios corrientes y otro, los choques de los que el portal da por siniestrados (en
AutoScout24, `ustate=A`). Uno solo con todo perdía los daños pequeños.
Las carpetas son como la de `train_photo_value.py`: `listado.json` y los vectores CLIP de las
fotos. En la de siniestrados solo cuentan las fotos etiquetadas. Las etiquetas están en `damage_labels.json`: anuncio -> número de foto -> 1 daño, 0 sano, -1 dudoso (no
se usa). Mide con validación cruzada: ningún coche se puntúa con un modelo que lo haya
visto. Con --export escribe `app/services/damage_weights.npz`; después hay que cambiar
`MODEL_VERSION` en `vision.py` para que se repita el análisis.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.services.vision import _SCENES, DAMAGE_WEIGHTS_PATH, load_label_vectors

_FOLDS = 5
_RANDOM_PHOTOS = 12_000  # fotos sin mirar, que casi siempre son sanas
_SCALE = 10.0  # los vectores miden 1: sin escalar, la regularización pesaría demasiado
_STEPS = 60
# Lo que se resta a la puntuación de cada detector (roces, choques) para que avisen tan a
# menudo como el anterior: el de choques, solo, saltaba con coches viejos o sucios.
_MARGINS = np.array([0.4, 3.4])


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


def train(x, cars, marks, crash_x, crash_cars, crash_marks) -> np.ndarray:
    """Una fila por detector: pesos y sesgo."""
    clean = marks != 1
    beta = np.stack(
        [
            fit(x, cars, marks),
            fit(
                np.concatenate([x[clean], crash_x]),
                np.concatenate([cars[clean], crash_cars]),
                np.concatenate([marks[clean], crash_marks]),
            ),
        ]
    )
    beta[:, -1] -= _MARGINS
    return beta


def scores(x: np.ndarray, beta: np.ndarray) -> np.ndarray:
    return (x @ beta[:, :-1].T + beta[:, -1]).max(1)


def folds(cars: np.ndarray) -> np.ndarray:
    return np.array([int(hashlib.md5(car.encode()).hexdigest(), 16) % _FOLDS for car in cars])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--crashes", type=Path, required=True)
    parser.add_argument("--export", action="store_true")
    args = parser.parse_args()

    x, cars, raw = load(args.cache)
    exterior, marks = raw >= -2, np.where(raw < -2, raw + 10, raw)
    crash_x, crash_cars, crash_marks = load(args.crashes)
    labelled = np.isin(crash_marks, (0, 1))
    crash_x, crash_cars, crash_marks = crash_x[labelled], crash_cars[labelled], crash_marks[labelled]

    fold, crash_fold = folds(cars), folds(crash_cars)
    score, crash_score = np.empty(len(x)), np.empty(len(crash_x))
    for part in range(_FOLDS):
        seen, crash_seen = fold != part, crash_fold != part
        beta = train(
            x[seen], cars[seen], marks[seen],
            crash_x[crash_seen], crash_cars[crash_seen], crash_marks[crash_seen],
        )
        score[~seen] = scores(x[~seen], beta)
        crash_score[~crash_seen] = scores(crash_x[~crash_seen], beta)

    damaged = set(cars[marks == 1])
    doubtful = set(cars[marks == -1]) - damaged
    print(f"{len(set(cars))} coches, {len(damaged)} con daño, {len(doubtful)} dudosos")
    print(f"{len(set(crash_cars))} siniestrados: {sum(crash_marks == 1)} fotos con daño, {sum(crash_marks == 0)} sin él")
    for probability in (0.8, 0.7, 0.6, 0.5, 0.4, 0.3):
        limit = np.log(probability / (1 - probability))
        flagged = set(cars[exterior & (score >= limit)])
        print(
            f"{probability}: {len(flagged & damaged)} con daño, {len(flagged & doubtful)} dudosos, "
            f"{len(flagged - damaged - doubtful)} falsas alarmas; en siniestrados, "
            f"{(crash_score[crash_marks == 1] >= limit).mean():.0%} de las fotos con daño y "
            f"{(crash_score[crash_marks == 0] >= limit).mean():.1%} de las otras"
        )

    if args.export:
        beta = train(x, cars, marks, crash_x, crash_cars, crash_marks).astype(np.float32)
        np.savez(DAMAGE_WEIGHTS_PATH, weights=beta[:, :-1], bias=beta[:, -1])
        print(f"Pesos escritos en {DAMAGE_WEIGHTS_PATH}")


if __name__ == "__main__":
    main()
