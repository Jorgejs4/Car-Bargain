"""Agregación del análisis visual por anuncio y evaluación de riesgo/contradicción (Fase 3).

Las señales agregadas se guardan en `listings.photo_signals`:
carrocería (`has_visible_damage`, `damage_types`) e interior
(`has_interior_damage`, `interior_damage_types`) por separado.

El Risk Score y `needs_review` combinan las señales de foto y de texto; la
contradicción texto/foto (ej. "unfallfrei" + foto dañada) sube el riesgo y
marca revisión manual. Nunca asumimos buen estado sin evidencia (`unknown`).
"""

from collections import Counter

from app.core.config import settings
from app.schemas.photo_analysis import PhotoAnalysisResult
from app.services.vision import CLEAN, INTERIOR_CLEAN, INTERIOR_LABELS, INTERIOR_WORN

_MIN_DAMAGE_PHOTOS = 2  # mínimo de fotos con daño para marcar has_visible_damage


def aggregate_photo_signals(analyses: list[PhotoAnalysisResult]) -> dict | None:
    """Agrega los resultados por foto en un único dict para `listings.photo_signals`.

    Solo marca `has_visible_damage=True` cuando al menos `_MIN_DAMAGE_PHOTOS`
    fotos distintas superan el umbral de probabilidad. Esto evita que un único
    falso positivo (reflejo mal clasificado como "cristal roto") contamine
    todo el anuncio.
    """
    if not analyses:
        return None

    interior = [a for a in analyses if a.label in INTERIOR_LABELS]
    exterior = [a for a in analyses if a.label not in INTERIOR_LABELS]
    damaged = [
        a for a in exterior if a.label != CLEAN and a.probability >= settings.damage_prob_min
    ]
    found = Counter(
        a.label
        for a in interior
        if a.label != INTERIOR_CLEAN and a.probability >= settings.damage_prob_min
    )
    # Un asiento roto suele salir en una sola foto y basta con ella. El desgaste
    # se confunde con fotos oscuras: hacen falta dos.
    interior_damage = sorted(
        label for label, n in found.items() if n >= (2 if label == INTERIOR_WORN else 1)
    )

    return {
        "photo_damage_prob": round(max((a.probability for a in damaged), default=0.0), 4),
        "has_visible_damage": len(damaged) >= _MIN_DAMAGE_PHOTOS,
        "damage_types": sorted({a.label for a in damaged}),
        "analyzed_images": len(analyses),
        "damaged_images": len(damaged),
        "exterior_images": len(exterior),
        "interior_images": len(interior),
        # None = no hay fotos del interior; no significa que esté bien.
        "has_interior_damage": bool(interior_damage) if interior else None,
        "interior_damage_types": interior_damage,
        "model_version": analyses[0].model_version,
    }


def evaluate_damage_risk(photo_signals: dict | None, text_signals: dict | None) -> tuple[float, bool]:
    """Devuelve `(risk_score 0..1, needs_review)` a partir de señales de foto y texto."""
    risk = 0.0
    needs_review = False

    if photo_signals and photo_signals.get("has_visible_damage"):
        risk += 0.5
        risk += 0.2 * len(photo_signals.get("damage_types") or [])

    if photo_signals and photo_signals.get("has_interior_damage"):
        risk += 0.1

    if text_signals:
        # Cualquier avería declarada (motor, caja, airbag...) pesa lo suyo.
        if text_signals.get("has_problem"):
            risk += 0.3
        for key in ("has_accident", "has_engine_issue", "has_rust"):
            if text_signals.get(key):
                risk += 0.2

        contradiction = bool(
            (text_signals.get("accident_free") and photo_signals and photo_signals.get("has_visible_damage"))
            or text_signals.get("text_contradiction")
        )
        if contradiction:
            needs_review = True
            risk += settings.contradiction_tolerance

    return min(round(risk, 3), 1.0), needs_review
