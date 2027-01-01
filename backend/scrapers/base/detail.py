"""Utilidades comunes para extraer texto de páginas de detalle.

Las páginas de listado suelen traer precio y fotos, pero no la descripción del
vendedor. Esta utilidad soporta metadatos HTML, JSON-LD y estados SSR comunes
sin depender de un proveedor de IA ni de una API de pago.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from html.parser import HTMLParser
from typing import Any

from scrapers.coches_net.parser import ParseError, route_data

_COCHES_NET_TRANSMISSION = {
    "COMMON.TRANSMISSION_MANUAL": "manual",
    "COMMON.TRANSMISSION_AUTOMATIC": "automatic",
}

_DESCRIPTION_KEYS = {
    "description",
    "descriptiontext",
    "sellerdescription",
    "addescription",
    "vehicledescription",
    "longdescription",
    "remarks",
    "comment",
    "commentaire",
    "omschrijving",
}
_TITLE_KEYS = {"title", "adtitle", "vehicletitle", "headline", "name"}
_SELLER_COMMENT_KEYS = {
    "sellercomment", "sellerremarks", "dealercomment", "dealernotes",
    "sellertext", "sellercomments", "vendorcomment", "advertisercomment",
}
_SELLER_COMMENT_RE = re.compile(
    r'"(?:sellerComment|sellerRemarks|dealerComment|dealerNotes|sellerText)"\s*:\s*"((?:\\.|[^"\\])*)"',
    re.IGNORECASE,
)


# Texto SEO del portal, no del vendedor. Tomarlo por una descripción hacía pasar
# por "revisados y sin averías" anuncios cuyo comentario nunca se había leído.
_PORTAL_BOILERPLATE_RE = re.compile(
    r"el mayor mercado de (?:automoción|coches)|"
    r"las mejores ofertas de .{0,60} en coches\.net|"
    r"disponible en .{0,80} por [\d.]+\s*€",
    re.IGNORECASE,
)


def is_portal_boilerplate(text: str | None) -> bool:
    return bool(text and _PORTAL_BOILERPLATE_RE.search(text))


def seller_text(text: str | None) -> str | None:
    """El texto si es del vendedor; `None` si está vacío o es del portal."""
    return None if not text or is_portal_boilerplate(text) else text


def _clean(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    value = re.sub(r"\s+", " ", html_lib.unescape(value)).strip()
    return value[:20000] if value else None


def extract_variant_from_title(title: str | None, brand: str | None, model: str | None) -> str | None:
    """Extrae la parte posterior a marca/modelo de títulos de portales."""
    if not title or not brand or not model:
        return None
    value = re.sub(r"\s+", " ", title).strip()
    prefix = re.compile(
        rf"^\s*{re.escape(brand)}\s+{re.escape(model)}(?:\s+{re.escape(model)})?\s*",
        re.IGNORECASE,
    )
    variant = prefix.sub("", value, count=1).strip(" -|/")
    return variant or None


def extract_record_description(record: dict) -> str | None:
    """Busca una descripción en un registro SSR sin asumir un único nombre."""
    found: list[str] = []

    def walk(value: Any, key: str = "") -> None:
        if isinstance(value, dict):
            for child_key, child in value.items():
                normalized = re.sub(r"[^a-z]", "", str(child_key).lower())
                if normalized in _DESCRIPTION_KEYS:
                    candidate = _clean(child.get("text") if isinstance(child, dict) else child)
                    if candidate and len(candidate) >= 20:
                        found.append(candidate)
                elif isinstance(child, (dict, list)):
                    walk(child, normalized)
        elif isinstance(value, list):
            for child in value:
                walk(child, key)

    walk(record)
    return max(found, key=len, default=None)


class _MetaParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.meta: dict[str, str] = {}
        self.scripts: list[tuple[str, str]] = []
        self._script_type = ""
        self._script_id = ""
        self._script_data: list[str] = []
        self._title_data: list[str] = []
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = {key.lower(): value or "" for key, value in attrs}
        if tag.lower() == "meta":
            name = (attrs_dict.get("name") or attrs_dict.get("property") or "").lower()
            content = attrs_dict.get("content")
            if name and content:
                self.meta[name] = content
        elif tag.lower() == "script":
            self._script_type = attrs_dict.get("type", "")
            self._script_id = attrs_dict.get("id", "")
            self._script_data = []
        elif tag.lower() == "title":
            self._in_title = True

    def handle_data(self, data: str) -> None:
        if self._script_type or self._script_id:
            self._script_data.append(data)
        if self._in_title:
            self._title_data.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script":
            if self._script_data:
                self.scripts.append((self._script_id, "".join(self._script_data)))
            self._script_type = ""
            self._script_id = ""
            self._script_data = []
        elif tag.lower() == "title":
            self._in_title = False

    @property
    def title(self) -> str | None:
        return _clean(" ".join(self._title_data))


def _walk_description(value: Any) -> str | None:
    candidates: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, child in node.items():
                normalized = re.sub(r"[^a-z]", "", str(key).lower())
                if normalized in _DESCRIPTION_KEYS:
                    candidate = _clean(child.get("text") if isinstance(child, dict) else child)
                    if candidate and len(candidate) >= 20:
                        candidates.append(candidate)
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    walk(value)
    return max(candidates, key=len, default=None)


def _walk_seller_comment(value: Any) -> str | None:
    candidates: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, child in node.items():
                normalized = re.sub(r"[^a-z]", "", str(key).lower())
                if normalized in _SELLER_COMMENT_KEYS:
                    candidate = _clean(child.get("text") if isinstance(child, dict) else child)
                    if candidate and len(candidate) >= 20:
                        candidates.append(candidate)
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    walk(value)
    return max(candidates, key=len, default=None)


def unescape(value: str) -> str:
    """Quita las entidades HTML; algunos vendedores las envían codificadas dos veces."""
    return html_lib.unescape(html_lib.unescape(value))


def seller_type(value: str | None) -> str | None:
    """Tipo de vendedor según el portal ("Dealer", "PrivateSeller", "Particular"...)."""
    value = (value or "").lower()
    if value.startswith(("private", "particular")):
        return "private"
    return "dealer" if value.startswith(("dealer", "profesional")) else None


def html_to_text(value: Any) -> str | None:
    """Descripción en HTML → texto, conservando los saltos de línea.

    Repetirlo sobre un texto ya limpio no lo cambia.
    """
    if not isinstance(value, str):
        return None
    text = re.sub(r"<\s*(?:br|hr|/p|/li|/div)\b[^>]*>", "\n", unescape(value), flags=re.IGNORECASE)
    # Solo etiquetas: un «<» suelto es del vendedor ("< 100.000 km").
    text = re.sub(r"</?[a-z][^<>]*>", " ", text, flags=re.IGNORECASE).replace("\r", "\n")
    lines = (re.sub(r"[^\S\n]+", " ", line).strip() for line in text.split("\n"))
    return "\n".join(line for line in lines if line)[:20000] or None


def _dig(node: Any, *path: str) -> Any:
    for key in path:
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    return node


_SPEC_FIELDS = {
    "modelGenerationId": "generation",
    "modelVariantId": "body",
    "motorTypeId": "engine",
    "trimLineId": "trim",
}


def _autoscout24_specs(vehicle: Any) -> dict[str, int]:
    """Los mismos códigos que da la página de resultados (`NormalizedListing.specs`)."""
    if not isinstance(vehicle, dict):
        return {}
    specs = {name: vehicle[code] for code, name in _SPEC_FIELDS.items() if isinstance(vehicle.get(code), int)}
    registered = re.match(r"\d{4}-(\d{2})", vehicle.get("firstRegistrationDateRaw") or "")
    if registered:
        specs["month"] = int(registered[1])
    return specs


def _autoscout24_equipment(vehicle: Any) -> list[int] | None:
    """Códigos de los extras: `rawData.equipment.as24[].id.raw`."""
    items = _dig(vehicle, "rawData", "equipment", "as24")
    codes = {_dig(item, "id", "raw") for item in items} if isinstance(items, list) else set()
    return sorted(code for code in codes if isinstance(code, int)) or None


def _autoscout24_detail(state: Any) -> dict[str, Any] | None:
    """Comentario del vendedor, estado declarado y CO₂ de una ficha de AutoScout24."""
    details = _dig(state, "props", "pageProps", "listingDetails")
    if not isinstance(details, dict):
        return None
    vehicle = details.get("vehicle")
    damage = _dig(vehicle, "rawData", "condition", "damage")
    co2 = _dig(vehicle, "co2emissionInGramPerKmWithFallback", "raw") or _dig(
        vehicle, "wltp", "co2EmissionsCombinedWithFallback", "raw"
    )
    weight = re.sub(r"\D", "", _dig(vehicle, "rawData", "emptyWeight", "formatted") or "")  # "1.955 kg"
    price = _dig(details, "prices", "public", "priceRaw")
    return {
        "active": details.get("status") != "Inactive",
        "price": float(price) if isinstance(price, (int, float)) and price > 0 else None,
        "description": html_to_text(details.get("description")),
        "seller_type": seller_type(_dig(details, "seller", "type")),
        "declared": {
            "currently_damaged": _dig(damage, "isCurrentlyDamaged"),
            "roadworthy": _dig(damage, "isRoadworthy"),
            "accident_free": _dig(damage, "accidentFree"),
            # `False` es también el valor por defecto del portal: solo informa `True`.
            "had_accident": _dig(vehicle, "hadAccident") or None,
            "repaired_damage": _dig(damage, "hasRepairedDamages") or None,
        },
        "co2_g_km": float(co2) if isinstance(co2, (int, float)) else None,
        "weight_kg": float(weight) if weight else None,
        "specs": _autoscout24_specs(vehicle),
        "equipment": _autoscout24_equipment(vehicle),
        "upholstery": _clean(_dig(vehicle, "upholstery")),
        "published_at": details.get("createdTimestampWithOffset"),
    }


def _coches_net_detail(raw_html: str) -> dict[str, Any] | None:
    """Texto del vendedor de una ficha de coches.net; `None` si no lo es."""
    try:
        ad = route_data(raw_html, "ad")["ad"]
    except ParseError:
        return None
    return {
        "title": _clean(ad.get("title")),
        "description": seller_text(html_to_text(ad.get("description"))),
        "seller_comment": None,
        "declared": {},
        "co2_g_km": None,
        "transmission": _COCHES_NET_TRANSMISSION.get(ad.get("transmissionType")),
    }


def extract_detail_text(raw_html: str) -> dict[str, Any]:
    """Devuelve título, comentario del vendedor, estado declarado y CO₂."""
    coches_net = _coches_net_detail(raw_html)
    if coches_net is not None:
        return coches_net

    parser = _MetaParser()
    parser.feed(raw_html)

    for script_id, script in parser.scripts:
        if script_id != "__NEXT_DATA__":
            continue
        try:
            detail = _autoscout24_detail(json.loads(script))
        except json.JSONDecodeError:
            detail = None
        if detail is not None:
            return {
                "title": _clean(parser.meta.get("og:title") or parser.title),
                "seller_comment": None,
                **detail,
            }

    title = parser.meta.get("og:title") or parser.meta.get("twitter:title") or parser.title
    description = parser.meta.get("og:description") or parser.meta.get("description")
    seller_comment = None

    for script_id, script in parser.scripts:
        candidate: Any = None
        candidate_description: str | None = None
        if script_id == "__NEXT_DATA__" or script.lstrip().startswith("{"):
            try:
                candidate = json.loads(script)
            except json.JSONDecodeError:
                candidate = None
        if candidate is not None:
            candidate_description = _walk_description(candidate)
            candidate_description = seller_text(candidate_description)
            description = candidate_description or description
            seller_comment = _walk_seller_comment(candidate) or seller_comment
            if not title:
                title = _walk_title(candidate)
        if candidate_description:
            break

    description = seller_text(description)
    # Último fallback para estados JS que no son JSON puro.
    if not description:
        match = re.search(
            r'"(?:description|descriptionText|sellerDescription|longDescription)"\s*:\s*"((?:\\.|[^"\\])*)"',
            raw_html,
            re.IGNORECASE,
        )
        if match:
            try:
                description = _clean(json.loads('"' + match.group(1) + '"'))
            except json.JSONDecodeError:
                description = _clean(match.group(1))

    match = _SELLER_COMMENT_RE.search(raw_html)
    if match:
        try:
            seller_comment = _clean(json.loads('"' + match.group(1) + '"'))
        except json.JSONDecodeError:
            seller_comment = _clean(match.group(1))
    return {
        "title": _clean(title),
        "description": seller_text(_clean(description)),
        "seller_comment": seller_text(seller_comment),
        "declared": {},
        "co2_g_km": None,
    }


def _walk_title(value: Any) -> str | None:
    if isinstance(value, dict):
        for key, child in value.items():
            normalized = re.sub(r"[^a-z]", "", str(key).lower())
            if normalized in _TITLE_KEYS:
                candidate = _clean(child)
                if candidate and len(candidate) >= 4:
                    return candidate
            nested = _walk_title(child)
            if nested:
                return nested
    elif isinstance(value, list):
        for child in value:
            nested = _walk_title(child)
            if nested:
                return nested
    return None
