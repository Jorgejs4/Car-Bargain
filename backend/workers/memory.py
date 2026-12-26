"""Memoria del worker: el servidor gratuito da 512 MB para todos sus procesos."""

import ctypes
import sys


def return_free_memory() -> None:
    """Devuelve al sistema la memoria ya liberada.

    En Linux, Python la suelta pero la biblioteca de C se la queda por si vuelve
    a hacer falta. El siguiente trabajo no siempre cabe en esos huecos, y el
    proceso crece un poco en cada ronda. Fuera de Linux no hace nada.
    """
    if not sys.platform.startswith("linux"):
        return
    trim = getattr(ctypes.CDLL(None), "malloc_trim", None)  # solo existe en glibc
    if trim is not None:
        trim(0)
