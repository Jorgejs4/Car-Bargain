"""Coste orientativo de reparar los desperfectos que declara el vendedor.

Los importes son los de la tabla `repair_estimates` (versión ES_2026). Solo
cubren estética: las averías excluyen al coche. Los daños vistos en fotos no
cuentan: el detector se equivoca a veces y solo sirve de aviso.
"""

from collections.abc import Iterable
from dataclasses import dataclass

RULES_VERSION = "ES_2026"

_COST_EUR: dict[str, float] = {"roces": 250.0, "óxido": 500.0}

_DAMAGE_BY_TEXT_SIGNAL = {"has_cosmetic_damage": "roces", "has_rust": "óxido"}


@dataclass(frozen=True, slots=True)
class RepairEstimate:
    cost: float = 0.0
    damages: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {"cost": self.cost, "damages": list(self.damages), "rules_version": RULES_VERSION}


def estimate_repairs(cosmetic_types: Iterable[str] | None) -> RepairEstimate:
    """Suma cada tipo de desperfecto declarado una vez."""
    damages = tuple(
        sorted(
            {_DAMAGE_BY_TEXT_SIGNAL[k] for k in cosmetic_types or [] if k in _DAMAGE_BY_TEXT_SIGNAL}
        )
    )
    return RepairEstimate(cost=sum(_COST_EUR[d] for d in damages), damages=damages)
