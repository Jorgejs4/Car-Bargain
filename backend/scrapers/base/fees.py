"""Gastos obligatorios que el vendedor cobra aparte del precio anunciado.

Solo cuenta un importe escrito junto al nombre de un gasto. No cuenta si el texto lo
da por incluido, opcional o inexistente, ni las tasas de matriculación del país de
origen, que al exportar no se pagan. «Precio sin gastos» sin cifra no se puede restar.
"""

import re

_FEE = re.compile(
    r"frais (?:de |d.)?(?:mise [àa] (?:la route|disposition)|mise en (?:route|main)|dossier|interm[ée]diation|pr[ée]paration)"
    r"|(?:aflever|rijklaarmaak)kosten|(?:überführungs|bereitstellungs)(?:kosten|pauschale)"
    r"|gastos de (?:gesti[oó]n|preparaci[oó]n|entrega)|zzgl\.?(?=[^\n]{0,40}garantie)",
    re.IGNORECASE,
)
_NOT_CHARGED = re.compile(
    r"facultati|option|auf wunsch|inclu|inbegrepen|compris|gratis|kostenlos|offert"
    r"|\b(?:geen|zonder|aucun|sans|ohne|keine|sin|senza)\b|sur devis",
    re.IGNORECASE,
)
# La cifra va con su moneda (algunos anuncios la escriben como «¤»).
_AMOUNT = re.compile(
    r"(?:€|\beur(?:os?)?\b)\s*[.:]?\s*(\d[\d. ]{0,6}\d)|(?<![\d.,])(\d{2,4})\s*(?:[.,]-+)?\s*(?:€|¤|eur)",
    re.IGNORECASE,
)
# Fuera de esto es el precio del coche u otra cosa.
_MIN_FEE, _MAX_FEE = 50.0, 2000.0
_BEFORE, _AFTER = 40, 90


def seller_fees(text: str | None) -> float:
    """El mayor gasto obligatorio que declara el texto; 0 si no declara ninguno.

    El mayor y no la suma: muchos anuncios repiten el mismo gasto en varios idiomas.
    """
    found = 0.0
    for line in (text or "").splitlines():
        for fee in _FEE.finditer(line):
            after = line[fee.end() : fee.end() + _AFTER]
            amount = _AMOUNT.search(after)
            if amount is None:
                continue
            clause = line[max(fee.start() - _BEFORE, 0) : fee.end() + amount.end() + 30]
            if _NOT_CHARGED.search(clause):
                continue
            value = float(re.sub(r"\D", "", amount[1] or amount[2]))
            if _MIN_FEE <= value <= _MAX_FEE:
                found = max(found, value)
    return found
