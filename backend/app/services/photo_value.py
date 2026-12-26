"""Nota de las fotos: cuánto cambia el precio por lo que se ve en ellas.

Es una regresión sobre los vectores CLIP de las fotos, entrenada con lo que cada
anuncio pide de más o de menos frente a coches equivalentes
(`scripts/train_photo_value.py`). Recoge desgaste, acabado y equipamiento a la
vista. Está en logaritmo del precio y solo vale para comparar coches del mismo
modelo: 0,05 más significa un 5 % más de precio.
"""

from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path

import numpy as np

WEIGHTS_PATH = Path(__file__).with_name("photo_value.npz")
# Al cambiar los pesos hay que subir la versión: el worker vuelve a puntuar todo.
PHOTO_VALUE_VERSION = "photo-value-v1"
# Con menos fotos la nota no es fiable.
MIN_EXTERIOR = 3
MIN_INTERIOR = 1


@lru_cache(maxsize=1)
def _weights() -> np.ndarray:
    with np.load(WEIGHTS_PATH) as data:
        return data["weights"]


def pool_photos(
    exterior: Sequence[np.ndarray], interior: Sequence[np.ndarray]
) -> np.ndarray | None:
    """Media de las fotos exteriores seguida de la media de las interiores."""
    if len(exterior) < MIN_EXTERIOR or len(interior) < MIN_INTERIOR:
        return None
    return np.concatenate([np.mean(exterior, axis=0), np.mean(interior, axis=0)])


def photo_value(exterior: Sequence[np.ndarray], interior: Sequence[np.ndarray]) -> float | None:
    """Nota del coche; None si faltan fotos (no significa que esté bien ni mal)."""
    pooled = pool_photos(exterior, interior)
    return None if pooled is None else round(float(pooled @ _weights()), 4)
