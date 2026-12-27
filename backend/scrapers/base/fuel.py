"""Híbridos enchufables que el portal agrupa con los demás híbridos.

Se venden muy por encima de un híbrido ligero, así que no son comparables. El nombre
comercial los distingue: "300 e", "xDrive30e", "GTE", "TFSI-e", "T6 Recharge"...
"""

import re

_PLUG_IN_RE = re.compile(
    r"\b(?:plug[- ]?in|phev|e-?hybrid|gte|tfsi[- ]?e|enchufable|recharge|twin[- ]engine)\b"
    r"|(?<!\d)\d{2,3} ?d?e\b",
    re.IGNORECASE,
)


def refine_fuel(fuel: str | None, text: str | None) -> str | None:
    """`hybrid` pasa a `plug-in-hybrid` si el nombre del coche lo dice."""
    return "plug-in-hybrid" if fuel == "hybrid" and _PLUG_IN_RE.search(text or "") else fuel
