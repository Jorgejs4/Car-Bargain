"""Nombres de marcas y modelos como los escriben los portales en sus direcciones."""

import re
import unicodedata


def slug(name: str) -> str:
    """"Citroën" → "citroen", "Land Rover" → "land-rover", "C 220" → "c-220"."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")
