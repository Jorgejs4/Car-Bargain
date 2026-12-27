"""Nombre del modelo en coches.net → el que usa AutoScout24.

coches.net agrupa por familia («Serie 3», «Clase C», «MINI») y deja la versión en el
título; AutoScout24 usa el modelo comercial («320», «C 220», «Cooper S»). Los coches
solo se comparan con los de su mismo modelo, así que hay que hablar el mismo idioma.

Son reglas de cómo nombra cada marca sus coches, no una lista de modelos. Si el título
no trae la versión, se deja la familia tal cual: no se adivina.
"""

import re

_BMW_FAMILY = re.compile(r"^serie \d$", re.IGNORECASE)
_BMW_VERSION = re.compile(r"\bM?([1-8]\d{2})(?!\d)|\b(M\d)\b", re.IGNORECASE)

_MERCEDES_FAMILY = re.compile(
    r"^(?:clase\s+)?(CL[AES]|GL[ABCEKS]|SL[CKS]?|[ABCEGMRSV])(?:\s+coup[eé])?$", re.IGNORECASE
)
_MERCEDES_VERSION = re.compile(r"\b(\d{2,3})(?!\d)")
_MERCEDES_LETTERS = {"M": "ML"}  # la Clase M se vendió como ML 320, ML 350...

_MINI_VERSION = re.compile(r"\b(john cooper works|cooper(?:\s+(?:se|sd|s|d|e))?|one(?:\s+d)?)\b", re.IGNORECASE)
_MINI_BODY = re.compile(r"\b(cabrio|clubman|countryman|paceman|coup[eé]|roadster)\b", re.IGNORECASE)

# Volkswagen: AutoScout24 separa estas versiones del modelo base.
_VOLKSWAGEN_VERSION = re.compile(r"\b(GTI|GTE|GTD|Variant|Alltrack)\b", re.IGNORECASE)
_VOLKSWAGEN_MODELS = {"golf", "passat", "polo"}


def _bmw(model: str, version: str) -> str | None:
    found = _BMW_VERSION.search(version) if _BMW_FAMILY.match(model) else None
    return (found[1] or found[2].upper()) if found else None


def _mercedes(model: str, version: str) -> str | None:
    family = _MERCEDES_FAMILY.match(model)
    number = _MERCEDES_VERSION.search(version) if family else None
    if not number:
        return None
    letters = family[1].upper()
    name = f"{_MERCEDES_LETTERS.get(letters, letters)} {number[1]}"
    # Los AMG completos llevan dos cifras (C 63); «C 220 AMG Line» solo es un acabado.
    return f"{name} AMG" if len(number[1]) == 2 else name


def _mini(model: str, version: str) -> str | None:
    found = _MINI_VERSION.search(version)
    if not found:
        return None
    words = found[1].lower().split()
    name = " ".join(w.upper() if w in {"se", "sd", "s", "d", "e"} else w.capitalize() for w in words)
    body = _MINI_BODY.search(f"{model} {version}")
    return f"{name} {body[1].capitalize()}" if body else name


def _volkswagen(model: str, version: str) -> str | None:
    found = _VOLKSWAGEN_VERSION.search(version) if model.lower() in _VOLKSWAGEN_MODELS else None
    if not found:
        return None
    suffix = found[1]
    return f"{model} {suffix.upper() if suffix.upper().startswith('GT') else suffix.capitalize()}"


_RULES = {"bmw": _bmw, "mercedes-benz": _mercedes, "mini": _mini, "volkswagen": _volkswagen}


def commercial_model(brand: str, model: str, title: str) -> str:
    """Modelo comercial según el título; la familia si no se puede saber."""
    rule = _RULES.get(brand.strip().lower())
    if rule is None:
        return model
    version = re.sub(rf"^\s*{re.escape(brand)}\s+{re.escape(model)}\b", "", title, flags=re.IGNORECASE)
    return rule(model.strip(), version) or model
