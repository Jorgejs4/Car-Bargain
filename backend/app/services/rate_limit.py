"""Límite de intentos en memoria: la API corre en un solo proceso.

No se limita por IP porque detrás del proxy del servidor todas parecen la misma.
"""

import threading
import time
from collections import deque


class AttemptLimiter:
    """Como mucho `limit` intentos por clave en los últimos `window` segundos."""

    def __init__(self, limit: int, window: float) -> None:
        self._limit = limit
        self._window = window
        self._attempts: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, now: float) -> None:
        for key in list(self._attempts):
            attempts = self._attempts[key]
            while attempts and attempts[0] <= now - self._window:
                attempts.popleft()
            if not attempts:
                del self._attempts[key]

    def blocked(self, key: str) -> bool:
        with self._lock:
            self._prune(time.monotonic())
            return len(self._attempts.get(key, ())) >= self._limit

    def add(self, key: str) -> None:
        with self._lock:
            self._attempts.setdefault(key, deque()).append(time.monotonic())

    def clear(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)
