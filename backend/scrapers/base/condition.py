"""Extracción local y gratuita de señales de estado desde texto.

El analizador es deliberadamente conservador y no depende de una API externa:
detecta expresiones explícitas en varios idiomas y separa ``problem``,
``clear`` y ``unknown``. La ausencia de una descripción nunca se interpreta
como buen estado.
"""

import re
from collections.abc import Sequence

from scrapers.base.fees import seller_fees

# Se guarda en cada análisis; subirla hace que los anuncios se reanalicen.
ANALYZER_VERSION = "lexicon-v7"

SIGNAL_KEYS = (
    "accident_free",
    "has_accident",
    "has_cosmetic_damage",
    "has_rust",
    "has_repaint",
    "has_engine_issue",
    "has_mechanical_issue",
    "has_gearbox_issue",
    "has_paper_issue",
    "has_fire_or_flood_damage",
    "not_running",
    "export_or_parts",
    "declared_damaged",
    "engine_replaced",
)

# Problemas graves: el anuncio no se valora ni sirve de comparable.
SEVERE_KEYS = (
    "has_accident",
    "has_engine_issue",
    "has_mechanical_issue",
    "has_gearbox_issue",
    "has_paper_issue",
    "has_fire_or_flood_damage",
    "not_running",
    "export_or_parts",
    "declared_damaged",
    # Con el motor cambiado, los km que se anuncian no describen el coche.
    "engine_replaced",
)

# Desperfectos estéticos: el anuncio se valora descontando la reparación.
COSMETIC_KEYS = ("has_cosmetic_damage", "has_rust", "has_repaint")

# Lexicón: señal -> patrones por idioma (regex, case-insensitive).
# Los patrones positivos/negativos se ordenan para no confundir "unfallfrei" con "unfallwagen".
_LEXICON: dict[str, dict[str, list[str]]] = {
    "de": {
        "accident_free": [r"\bunfallfrei(?:heitsbescheinigung)?\b", r"\bunfallfreier\b", r"\bohne unfall\b"],
        "has_accident": [r"\bunfallwagen\b", r"\bunfallschaden\b", r"\bunfall beschädigt\b", r"\bmit unfall\b", r"\bunfallfahrzeug\b", r"\bunfallauto\b", r"\b(?:unfall|vor)schaden\b[^.!?\n]{0,30}\b(?:repariert|instandgesetzt|behoben)\b", r"\breparierte[rn]? (?:unfall|vor)schaden\b"],
        "has_cosmetic_damage": [r"\bkratzer\b", r"\bbeule(?:n)?\b", r"\bdelle(?:n)?\b", r"\bsteinschlag\b"],
        "has_rust": [r"\brost\b", r"\bkorrosion\b", r"\bverrostet\b"],
        "has_repaint": [r"\bnachlackiert\b", r"\bteillackiert\b", r"\bneu lackiert\b", r"\bneulackierung\b", r"\bneulackiert\b"],
        "has_engine_issue": [r"\bmotorschaden\b", r"\bmotor defekt\b", r"\bmotor kaputt\b", r"\bmotorprobleme?\b", r"\bprobleme? mit dem motor\b", r"\bzahnrie?m+en gerissen\b", r"\bsteuerkette gerissen\b", r"\bzylinderkopfdichtung defekt\b", r"\bturbo(?:lader)? defekt\b"],
        "has_mechanical_issue": [r"\bmechanischer schaden\b", r"\breparaturbedürftig\b", r"\breparatur nötig\b", r"\bdefekte?[rns]?\b", r"\b(?:öl|kühlwasser)verlust\b", r"\bverliert (?:öl|wasser)\b", r"\bstartet (?:sehr )?schlecht\b", r"\bspringt (?:sehr )?schlecht an\b"],
        "has_gearbox_issue": [r"\bgetriebeschaden\b", r"\bgetriebe defekt\b", r"\bgetriebe kaputt\b", r"\bkupplung defekt\b"],
        "has_paper_issue": [r"\bohne papiere\b", r"\bkeine papiere\b", r"\bohne fahrzeugbrief\b", r"\b(?:ohne|kein) tüv\b"],
        "has_fire_or_flood_damage": [r"\bbrandschaden\b", r"\bfeuerschaden\b", r"\bwasserschaden\b", r"\bflutschaden\b", r"\bhagelschaden\b"],
        "not_running": [r"\bnicht fahrbereit\b", r"\bnicht fahrfähig\b", r"\bnicht fahrend\b", r"\bspringt nicht an\b", r"\bstartet nicht\b"],
        "export_or_parts": [r"\bals ersatzteil\b", r"\bteileträger\b", r"\bnur export\b", r"\bexportfahrzeug\b", r"\bbastler\w*\b", r"\bteilespender\b", r"\bzum ausschlachten\b"],
    },
    "es": {
        "accident_free": [r"\bsin accidentes?\b", r"\bsin golpes\b", r"\bnunca accidentado\b", r"\bsin siniestros?\b"],
        "has_accident": [r"\baccidentad[oa]\b", r"\bchocad[oa]\b", r"\bdado de baja\b", r"\bsiniestrad[oa]\b", r"\bcon accidentes?\b", r"\b(?:sufri[oó]|ha sufrido|tuvo|ha tenido)\b[^.!?\n]{0,20}\b(?:accidente|siniestro)s?\b", r"\b(?:accidente|siniestro)\b[^.!?\n]{0,30}\breparad[oa]\b"],
        "has_cosmetic_damage": [r"\broces?\b", r"\babolladuras?\b", r"\brayad[oa]s?\b", r"\bgolpes?\b", r"\bmarcas de uso\b", r"\bdaños? de chapa\b"],
        "has_rust": [r"\bóxido\b", r"\bherrumbre\b", r"\boxidad[oa]\b"],
        "has_repaint": [r"\brepintad[oa]\b", r"\brepinturas?\b"],
        "has_engine_issue": [r"\baver[ií]as? (?:de|del|en el) motor\b", r"\b(?:problemas?|fallos?) (?:de|del|en el|con el) motor\b", r"\bmotor (?:averiado|defectuoso|roto|gripado|fundido|estropeado)\b", r"\bjunta de (?:la )?culata (?:rota|quemada|da[ñn]ada)\b", r"\bcorrea (?:de (?:la )?distribuci[oó]n )?rota\b", r"\bturbo (?:roto|averiado)\b", r"\bmotor reparado\b", r"\breparaci[oó]n de motor\b", r"\bcheck engine\b"],
        "has_mechanical_issue": [r"\baveriad[oa]s?\b", r"\b(?:con|tiene|presenta) (?:una |alguna )?aver[ií]as?\b", r"\baver[ií]a (?:mec[aá]nica|el[eé]ctrica)\b", r"\bfallos? (?:mec[aá]nico|el[eé]ctrico)s?\b", r"\b(?:pierde|fuga de|p[eé]rdida de) (?:aceite|agua|refrigerante)\b", r"\bproblema mec[aá]nico\b", r"\bdefecto mec[aá]nico\b", r"\bpara reparar\b", r"\bnecesita reparaci[oó]n\b"],
        "has_gearbox_issue": [r"\b(?:problemas?|fallos?|aver[ií]a) (?:de|del|en|con) (?:la |el )?(?:caja|cambio|embrague)\b", r"\bcaja de cambios? averiad[ao]\b", r"\bcaja de cambios? rota\b", r"\bembrague averiad[oa]\b", r"\bembrague gastado\b", r"\bcambio defectuoso\b"],
        "has_paper_issue": [r"\bsin papeles?\b", r"\bsin documentaci[oó]n\b", r"\bsin permiso de circulaci[oó]n\b", r"\bsin itv\b", r"\bno tiene papeles?\b"],
        "has_fire_or_flood_damage": [r"\bincendiad[oa]\b", r"\bdaño por agua\b", r"\binundad[oa]\b", r"\bdaño por granizo\b"],
        "not_running": [r"\bno arranca\b", r"\b(?:coche|motor|veh[ií]culo) no funciona\b", r"\bno circula\b", r"\bno es conducible\b"],
        "export_or_parts": [r"\bpara (?:piezas?|desguace)\b", r"\bdespiece\b", r"\bsolo para exportaci[oó]n\b", r"\bveh[ií]culo de exportaci[oó]n\b"],
    },
    "fr": {
        "accident_free": [r"\bsans accident\b", r"\bjamais accident[ée]\b"],
        "has_accident": [r"\baccident[ée]\b", r"\baccident[eé]e\b", r"\bv[eé]hicule accident[ée]\b"],
        "has_cosmetic_damage": [r"\brayures?\b", r"\bbosses?\b", r"(?<!pare-)(?<!pare )\bchocs?\b", r"\bcarrosserie endommag[ée]e\b"],
        "has_rust": [r"\brouille\b", r"\bcorrosion\b"],
        "has_repaint": [r"\brepeint\b", r"\brepeinture\b", r"\bpeinture refaite\b"],
        "has_engine_issue": [r"\bmoteur (?:hs|[àa] refaire)\b", r"\bpanne moteur\b", r"\bprobl[eè]mes? (?:de |au )?moteur\b", r"\bcourroie cass[ée]e\b", r"\bmoteur d[ée]fectueux\b", r"\bmoteur cass[ée]\b"],
        "has_mechanical_issue": [r"\ben panne\b", r"\bfuite d['’]huile\b", r"\bpanne m[ée]canique\b", r"\bprobl[eè]me m[ée]canique\b", r"\b[àa] r[ée]parer\b"],
        "has_gearbox_issue": [r"\bbo[iî]te de vitesses? hs\b", r"\bembrayage hs\b"],
        "has_paper_issue": [r"\bsans papiers?\b", r"\bsans carte grise\b", r"\bsans contr[oô]le technique\b"],
        "has_fire_or_flood_damage": [r"\bincendi[ée]\b", r"\bd[eé]g[aâ]t des eaux\b", r"\binond[ée]\b", r"\bgr[eê]le\b"],
        "not_running": [r"\bnon roulant\b", r"\bne d[eé]marre pas\b", r"\bne roule pas\b"],
        "export_or_parts": [r"\bpour pi[eè]ces\b", r"\bpour export\b", r"\bvendu pour pi[eè]ces\b"],
    },
    "it": {
        "accident_free": [r"\bmai incidentata\b", r"\bsenza incidenti\b"],
        "has_accident": [r"\bincidentat[ao]\b", r"\bdanneggiat[ao]\b", r"\bveicolo incidentato\b"],
        "has_cosmetic_damage": [r"\bgraffi\b", r"\bammaccature?\b", r"\bbotte\b", r"\bdanni alla carrozzeria\b"],
        "has_rust": [r"\bruggine\b", r"\bcorrosione\b"],
        "has_repaint": [r"\briverniciata\b", r"\briverniciatura\b"],
        "has_engine_issue": [r"\bmotore (?:rotto|guasto|fuso|da rifare)\b", r"\bproblem[ai] (?:al|di) motore\b"],
        "has_mechanical_issue": [r"\bguast[oai]\b", r"\bperde (?:olio|acqua)\b", r"\bperdita (?:di )?olio\b", r"\bproblema meccanico\b", r"\bda riparare\b"],
        "has_gearbox_issue": [r"\bcambio rotto\b", r"\bfrizione guasta\b"],
        "has_paper_issue": [r"\bsenza documenti\b", r"\bsenza libretto\b", r"\bsenza revisione\b"],
        "has_fire_or_flood_damage": [r"\bdanni da incendio\b", r"\bdanni d'acqua\b", r"\balluvionata\b", r"\bgrandine\b"],
        "not_running": [r"\bnon marciante\b", r"\bnon parte\b", r"\bnon funzionante\b"],
        "export_or_parts": [r"\bper ricambi\b", r"\bsolo export\b", r"\bda demolizione\b"],
    },
    "nl": {
        "accident_free": [r"\bongevalvrij\b", r"\bschadevrij\b"],
        "has_accident": [r"\bauto met schade\b", r"\bongevalauto\b", r"\bongevalschade\b", r"\bschadeauto\b"],
        "has_cosmetic_damage": [r"\bkrassen\b", r"\bdeuken\b", r"\bdeuk(en)?\b", r"\bcarrosserieschade\b"],
        "has_rust": [r"\broest\b", r"\bcorrosie\b"],
        "has_repaint": [r"\bovergespoten\b"],
        "has_engine_issue": [r"\bmotor defect\b", r"\bmotorschade\b", r"\bmotor kapot\b", r"\bmotorprobleem\b", r"\bmotorproblemen\b"],
        "has_mechanical_issue": [r"\bdefecte?\b", r"\bolielekkage\b", r"\blekt olie\b", r"\breparatie nodig\b", r"\bte repareren\b"],
        "has_gearbox_issue": [r"\bversnellingsbak defect\b", r"\bkoppeling defect\b"],
        "has_paper_issue": [r"\bzonder papieren\b", r"\bgeen kentekenbewijs\b", r"\bzonder apk\b"],
        "has_fire_or_flood_damage": [r"\bbrandschade\b", r"\bwaterschade\b", r"\boverstromingsschade\b", r"\bhagelschade\b"],
        "not_running": [r"\bniet rijklaar\b", r"\bstart niet\b", r"\bloopt niet\b"],
        "export_or_parts": [r"\bvoor onderdelen\b", r"\balleen export\b", r"\bsloperij\b"],
    },
    "en": {
        "accident_free": [r"\baccident[- ]free\b", r"\bnever crashed\b"],
        "has_accident": [r"\baccident damaged\b", r"\bcrashed\b", r"\baccident car\b", r"\bwrite[- ]off\b", r"\b(?:had|been in) an accident\b", r"\bsalvage title\b", r"\b(?:minor|previous|accident|collision) damage\b[^.!?\n]{0,30}\brepaired\b"],
        "has_cosmetic_damage": [r"\bscratches?\b", r"\bdents?\b", r"\bbody damage\b", r"\bcosmetic damage\b"],
        "has_rust": [r"\brust\b", r"\bcorrosion\b"],
        "has_repaint": [r"\brepainted\b", r"\bresprayed\b", r"\brepaint\b"],
        "has_engine_issue": [r"\bengine failure\b", r"\bengine damage\b", r"\bengine faulty\b", r"\bblown engine\b", r"\bengine (?:problem|trouble|issue)s?\b"],
        "has_mechanical_issue": [r"\bmechanical fault\b", r"\bmechanical issue\b", r"\bneeds repair\b", r"\bbroken down\b", r"\boil leak\b", r"\bspares or repairs?\b"],
        "has_gearbox_issue": [r"\bgearbox fault\b", r"\btransmission fault\b", r"\bclutch fault\b"],
        "has_paper_issue": [r"\bno papers\b", r"\bno documents\b", r"\bwithout registration\b", r"\bno mot\b"],
        "has_fire_or_flood_damage": [r"\bfire damaged\b", r"\bflood damaged\b", r"\bwater damaged\b", r"\bhail damage\b"],
        "not_running": [r"\bnon[- ]runner\b", r"\bdoes not start\b", r"\bnot running\b"],
        "export_or_parts": [r"\bfor parts\b", r"\bparts only\b", r"\bexport only\b"],
    },
}

_SUPPORTED_LANGS: set[str] = set(_LEXICON)

# Un accidente se busca en todos los idiomas: hay anuncios escritos en otro que el
# de su país (un coche de España descrito en inglés).
# Motor sustituido, por idioma. Va aparte de la avería: el motor funciona.
_ENGINE_REPLACED = {
    "de": [r"\b(?:austausch|tausch)motor\b", r"\bmotor (?:wurde )?(?:getauscht|ausgetauscht)\b"],
    "es": [r"\bmotor (?:sustituido|reemplazado|de intercambio)\b", r"\bcambio de motor\b"],
    "fr": [r"\bmoteur (?:remplac[ée]|chang[ée]|[ée]change standard)", r"\b[ée]change standard (?:du )?moteur\b"],
    "it": [r"\bmotore (?:sostituito|di rotazione)\b", r"\bsostituzione (?:del )?motore\b"],
    "nl": [r"\bruilmotor\b", r"\bmotor (?:is )?vervangen\b"],
    "en": [r"\breplace(?:d|ment) engine\b", r"\bengine (?:was )?replaced\b"],
}
for _lang, _patterns in _ENGINE_REPLACED.items():
    _LEXICON[_lang]["engine_replaced"] = _patterns

_ANY_LANGUAGE = ("accident_free", "has_accident")

_LANG_BY_COUNTRY = {
    "DE": "de",
    "AT": "de",
    "CH": "de",
    "ES": "es",
    "FR": "fr",
    "LU": "fr",
    "IT": "it",
    "NL": "nl",
    "BE": "nl",
}


# Países donde el vendedor escribe habitualmente en más de un idioma.
_MULTILINGUAL = {"BE": ("nl", "fr"), "LU": ("fr", "de"), "CH": ("de", "fr", "it")}


def languages_for_country(country: str | None) -> tuple[str, ...]:
    """Idiomas en los que conviene buscar averías para un país ISO.

    Si no se conoce el país se prueban todos: leer una avería en el idioma
    equivocado daría el coche por sano.
    """
    code = (country or "").upper()
    if code in _MULTILINGUAL:
        return _MULTILINGUAL[code]
    return (_LANG_BY_COUNTRY[code],) if code in _LANG_BY_COUNTRY else tuple(_LEXICON)


def language_for_country(country: str | None) -> str:
    """Devuelve el idioma de análisis más probable para un país ISO."""
    return _LANG_BY_COUNTRY.get((country or "").upper(), "en")


def _compile(lang: str) -> dict[str, list[re.Pattern]]:
    return {signal: [re.compile(p, re.IGNORECASE) for p in patterns] for signal, patterns in _LEXICON[lang].items()}


_COMPILED = {lang: _compile(lang) for lang in _LEXICON}


def _confidence_for(n_matches: int, total: int) -> float:
    if total == 0:
        return 0.0
    if total >= 3:
        return 0.9
    if total == 2:
        return 0.8
    return 0.7


_NEGATION_RE = re.compile(
    r"\b(?:sin|no|ni|nunca|ning[uú]n[ao]?|libre de|ausencia de|"
    r"ohne|kein(?:e[nmrs]?)?|nicht|nie|"
    r"sans|pas de|aucune?|jamais|"
    r"senza|nessun[ao]?|mai|"
    r"zonder|geen|niet|"
    r"without|never|not)"
    r"(?:\s+[\wáéíóúüäöß'-]+){0,3}\s*$",
    re.IGNORECASE,
)

# Frases comerciales que nombran averías sin que el coche las tenga:
# "Ankauf auch mit Motorschaden", "garantía contra averías mecánicas"...
_COMMERCIAL_RE = re.compile(
    r"\b(?:ankauf|inzahlungnahme|wir kaufen|compramos|nous (?:r?achetons)|"
    r"compriamo|wij kopen|inkoop|we buy)\b[^.!?\n]*$",
    re.IGNORECASE,
)
_WARRANTY_RE = re.compile(
    r"(?<!sin )(?<!ohne )(?<!sans )(?<!senza )(?<!zonder )(?<!without )"
    r"\b(?:garant|warranty|asistencia|assistance|assistenza|cobertura|versicher)\w*"
    r"(?:\s+[\wáéíóúüäöß'-]+){0,4}\s*$",
    re.IGNORECASE,
)


def _is_negated(text: str, start: int) -> bool:
    """Evita marcar ``sin averías``/``kein Unfallwagen`` como una avería."""
    return bool(_NEGATION_RE.search(text[max(0, start - 48):start]))


def _is_commercial(text: str, start: int) -> bool:
    prefix = text[max(0, start - 140):start]
    return bool(_COMMERCIAL_RE.search(prefix) or _WARRANTY_RE.search(prefix))


# Estas expresiones ya contienen la negación ("no arranca", "ohne Papiere").
_SELF_NEGATED = ("accident_free", "has_paper_issue", "not_running", "export_or_parts")


def _find_signal(text: str, signal: str, patterns: list[re.Pattern]) -> str | None:
    """Primera mención real de la señal, saltando negaciones y frases comerciales."""
    for pattern in patterns:
        for match in pattern.finditer(text):
            if signal not in _SELF_NEGATED and _is_negated(text, match.start()):
                continue
            if signal != "accident_free" and _is_commercial(text, match.start()):
                continue
            return match.group(0)
    return None


def extract_condition_signals(
    text: str | None,
    *,
    lang: str | Sequence[str] = "de",
    source: str = "description",
    title: str | None = None,
    description: str | None = None,
    declared: dict | None = None,
) -> dict:
    """Devuelve un dict JSONB-ready con las señales de estado detectadas.

    `lang` admite varios idiomas (Bélgica, Luxemburgo, Suiza). `declared` son los
    datos de estado que el portal publica como campos (`currently_damaged`,
    `roadworthy`, `had_accident`, `accident_free`) y pesan más que el texto.

    Si no hay texto ni datos declarados, todo queda como desconocido.
    """
    text_available = bool(text and text.strip())
    description_available = bool(description and description.strip())
    empty: dict = {key: False for key in SIGNAL_KEYS}
    empty.update(
        {
            "text_contradiction": False,
            "keywords_found": [],
            "problem_types": [],
            "highlights": [],
            "has_problem": False,
            "has_papers": None,
            "has_warranty": None,
            "text_status": "unknown",
            "text_available": text_available,
            "description_available": description_available,
            "cosmetic_types": [],
            "deal_eligible": False,
            "seller_fees": seller_fees(text),
            "source": source,
            "confidence": 0.0,
            "analyzer_version": ANALYZER_VERSION,
        }
    )
    declared = {k: v for k, v in (declared or {}).items() if v is not None}
    if not text and not declared:
        return empty
    text = text or ""

    langs = (lang,) if isinstance(lang, str) else tuple(lang)
    for code in langs:
        if code not in _SUPPORTED_LANGS:
            raise ValueError(f"Idioma no soportado: {code}")

    found: list[str] = []
    signals: dict[str, bool] = {}
    for code in dict.fromkeys((*langs, *_LEXICON)):
        for signal, patterns in _COMPILED[code].items():
            if signal in signals or (code not in langs and signal not in _ANY_LANGUAGE):
                continue
            keyword = _find_signal(text, signal, patterns)
            if keyword:
                signals[signal] = True
                found.append(keyword)

    if declared.get("currently_damaged") is True:
        signals["declared_damaged"] = True
    if declared.get("roadworthy") is False:
        signals["not_running"] = True
    if declared.get("had_accident") is True or declared.get("repaired_damage") is True:
        signals["has_accident"] = True
    if declared.get("accident_free") is True:
        signals["accident_free"] = True

    result: dict = {**empty, **{key: signals.get(key, False) for key in SIGNAL_KEYS}}

    # Decir "sin accidentes" y describir un accidente es una contradicción: se
    # conserva el accidente (lo prudente) y el anuncio pasa a revisión manual.
    contradiction = bool(result["accident_free"] and result["has_accident"])
    problem_types = [key for key in SEVERE_KEYS if result[key]]
    cosmetic_types = [key for key in COSMETIC_KEYS if result[key]]
    papers_ok_patterns = re.compile(
        r"(?:papeles|documentaci[oó]n)\s+en\s+regla|"
        r"papiers\s+en\s+r[eè]gle|documenti\s+in\s+regola|"
        r"documenten\s+in\s+orde|documents?\s+in\s+order|"
        r"papers?\s+in\s+order|vollst[aä]ndige papiere|alle papiere",
        re.IGNORECASE,
    )
    has_papers = True if papers_ok_patterns.search(text) else None
    if result["has_paper_issue"]:
        has_papers = False
    has_warranty = None
    warranty_patterns = re.compile(
        r"\b(?:garant[ií]a|garantie|garanzia|warranty)\b", re.IGNORECASE
    )
    no_warranty_patterns = re.compile(
        r"(?:\bsin\b|\bohne\b|\bsans\b|\bsenza\b|\bzonder\b|\bwithout\b)\s+"
        r"(?:garant[ií]a|garantie|garanzia|warranty)",
        re.IGNORECASE,
    )
    if warranty_patterns.search(text) and not no_warranty_patterns.search(text):
        has_warranty = True
    elif no_warranty_patterns.search(text):
        has_warranty = False

    text_status = "problem" if problem_types else "clear"
    highlights = problem_types + cosmetic_types
    if has_papers is True:
        highlights.append("papeles/documentación en regla")
    if has_warranty is True:
        highlights.append("garantía")
    if has_warranty is False:
        highlights.append("sin garantía indicada")

    result.update(
        {
            "text_contradiction": contradiction,
            "keywords_found": found,
            "problem_types": problem_types,
            "cosmetic_types": cosmetic_types,
            "declared": declared,
            "highlights": highlights,
            "has_problem": bool(problem_types),
            "has_papers": has_papers,
            "has_warranty": has_warranty,
            "text_status": text_status,
            "deal_eligible": bool(description_available and not problem_types),
            "source": source,
            "confidence": _confidence_for(len(signals), len(SIGNAL_KEYS)),
        }
    )
    return result
