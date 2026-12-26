"""Coste orientativo de reparar los desperfectos vistos en fotos o texto.

Los importes de carrocería son los de la tabla `repair_estimates` (versión
ES_2026); los de interior son estimaciones propias pendientes de contrastar
con talleres. Solo cubren estética: las averías excluyen al coche.
"""

from collections.abc import Iterable
from dataclasses import dataclass

RULES_VERSION = "ES_2026"

_COST_EUR: dict[str, float] = {
    # Exterior
    "roces": 250.0,
    "abolladura": 600.0,
    "óxido": 500.0,
    "cristal roto": 350.0,
    # Interior
    "tapicería dañada": 300.0,
    "interior desgastado": 150.0,
    "interior sucio": 100.0,
}

_DAMAGE_BY_TEXT_SIGNAL = {"has_cosmetic_damage": "roces", "has_rust": "óxido"}


@dataclass(frozen=True, slots=True)
class RepairEstimate:
    cost: float = 0.0
    damages: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {"cost": self.cost, "damages": list(self.damages), "rules_version": RULES_VERSION}


def estimate_repairs(
    cosmetic_types: Iterable[str] | None, photo_signals: dict | None
) -> RepairEstimate:
    """Suma cada tipo de desperfecto una vez, aunque salga en texto y en fotos."""
    photos = photo_signals or {}
    damages = {
        _DAMAGE_BY_TEXT_SIGNAL[key] for key in cosmetic_types or [] if key in _DAMAGE_BY_TEXT_SIGNAL
    }
    if photos.get("has_visible_damage"):
        damages.update(photos.get("damage_types") or [])
    damages.update(photos.get("interior_damage_types") or [])
    known = tuple(sorted(d for d in damages if d in _COST_EUR))
    return RepairEstimate(cost=sum(_COST_EUR[d] for d in known), damages=known)
