"""Normaliza las mayusculas de los textos de producto (nombre y marca).

Problema medido (2026-12-01): en caloria_food.db (AESAN) el 97,7 % de los nombres
y el 99,9 % de las marcas estan en MAYUSCULAS. En los planos OFF hay de todo:
mayusculas, minusculas y mezclas.

Reglas (solo cambian las mayusculas; nunca letras, acentos, espacios ni signos):
  * Un texto con mezcla real de mayusculas y minusculas se deja igual: lo escribio
    alguien a proposito (p. ej. "Oreo thin crisps", "Hacendado").
  * Un texto "en mayusculas" (>= 80 % de las letras con caso) o todo en minusculas
    se normaliza:
      - marca: cada palabra con inicial mayuscula ("EL CORTE INGLES" ->
        "El Corte Ingles"), salvo particulas en medio ("de", "la", "y"...);
      - nombre: tipo frase ("LECHE ENTERA" -> "Leche entera"). Si el nombre empieza
        por la marca, esa parte toma la forma de la marca normalizada
        ("HACENDADO SNACK DE TRIGO" -> "Hacendado snack de trigo").
  * Se conservan: palabras que ya mezclan mayusculas y minusculas ("(Mercadona)"),
    siglas conocidas (UHT, BBQ, DOP...), codigos tipo vitamina (B6, B12, D3, Q10) y
    las letras de vitamina ("VITAMINAS A, C Y E" -> "vitaminas A, C y E").
  * Es idempotente: aplicarla dos veces da lo mismo que una.
  * Unica conversion de letra: la "İ" turca pasa a "i" (es su minuscula); la "ı" y la
    "ß" no cambian. Los nombres propios dentro del nombre quedan en minuscula
    ("JAMON CURADO DO TERUEL" -> "Jamon curado DO teruel"): no se pueden distinguir.
No corrige abreviaturas (CHCLT, CN) ni acentos que faltan: eso cambiaria el texto.
"""
from __future__ import annotations

import re

CAPS_RATIO = 0.8
MAX_MIXED_SHARE = 0.25          # nombres
MAX_MIXED_SHARE_BRAND = 0.5     # marcas: 2-3 palabras, "MONT-PALAU (Mercadona)"

# Siglas que se dejan en mayusculas dentro de un nombre.
ACRONYMS = {
    "UHT", "BBQ", "DOP", "IGP", "DOC", "DOCG", "AOP", "AOC", "ETG", "STG",
    "XL", "XXL", "XS", "BCAA", "CBD", "ADN", "UE", "USA", "UK", "EEUU", "EE.UU.",
    "PET", "TV", "OGM", "MSC", "ASC", "IFS", "BRC", "HMB", "MCT", "CLA", "DHA",
    "EPA", "PH", "II", "III", "IV", "VI", "VII", "VIII", "IX", "XII",
}
# "DO" = Denominacion de Origen en espanol; en portugues o polaco es una preposicion.
# Solo se conserva cuando se pide (export_caloria.py lo pide para AESAN).
ACRONYMS_ES = frozenset({"DO"})
VITAMIN_WORDS = {"vitamina", "vitaminas", "vit", "vit.", "vitamin", "vitamins", "vitamine", "vitamines"}
# Particulas que van en minuscula dentro de una marca (no al principio).
PARTICLES = {
    "de", "del", "la", "las", "los", "el", "y", "e", "en", "con", "a", "al",
    "i", "d'", "di", "da", "do", "du", "des", "le", "les", "et", "van", "von", "que",
    "der", "den", "and", "of", "the", "&",
}
_VIT_CODE = re.compile(r"^(?:[A-Z]\d{1,2})+$")      # B6, B12, D3, A2A2, Q10
_TOKEN = re.compile(r"(\S+)")
_INITIALS = re.compile(r"^(?:[^\W\d_]\.)+[^\W\d_]?$")   # S.A., S.L, EE.UU.


def _safe_lower(s: str) -> str:
    """lower() letra a letra, solo si es reversible ("İ" y "ẞ" no cambian)."""
    s = s.replace("İ", "i")         # I turca con punto: su minuscula es "i"
    low = s.lower()                 # en bloque: respeta la sigma final griega (Σ -> ς)
    if len(low) == len(s):
        return "".join(lc if lc.upper() == c else c for c, lc in zip(s, low))
    out = []
    for c in s:
        lc = c.lower()
        out.append(lc if len(lc) == 1 and lc.upper() == c else c)
    return "".join(out)


def _safe_upper(c: str) -> str:
    """Inicial mayuscula de una letra, solo si es reversible y la escritura la usa.
    Se usa title() y no upper(): el georgiano (Mkhedruli) no tiene inicial mayuscula y
    upper() lo pasaria a Mtavruli ("პ" -> "Პ"), que ademas FTS5 no iguala."""
    tc = c.title()
    if tc == c:
        return c                                               # georgiano, ya mayuscula
    return tc if len(tc) == 1 and tc.lower() == c else c       # "ı" y "ß" no cambian


def _cased(s: str):
    return [c for c in s if c.isupper() or c.islower()]


def text_mode(s: str | None, max_mixed: float = MAX_MIXED_SHARE) -> str:
    """'caps' (>= 80 % mayusculas), 'lower' (todo minusculas), 'mixed' o 'none'.
    Las palabras que ya mezclan mayusculas y minusculas ("(Mercadona)") se cuentan
    como mayusculas: se conservan tal cual y no deben impedir normalizar el resto."""
    total = up = words = mixed = 0
    for t in (s or "").split():
        letters = _cased(t)
        if not letters:
            continue
        words += 1
        if _is_mixed_token(t):
            mixed += 1
            continue
        total += len(letters)
        up += sum(c.isupper() for c in letters)
    if not words:
        return "none"
    if mixed == 0 and up == 0:
        return "lower"
    # Mayusculas con alguna palabra mixta suelta (<= 25 %): "MONT-PALAU (Mercadona) ...".
    # Con mas palabras mixtas es un titulo escrito a mano ("Turkey BLT on Sourdough").
    if total and up / total >= CAPS_RATIO and mixed <= max_mixed * words:
        return "caps"
    return "mixed"


def _is_mixed_token(t: str) -> bool:
    letters = _cased(t)
    return any(c.isupper() for c in letters) and any(c.islower() for c in letters)


def _core(t: str) -> str:
    """Palabra sin signos de los extremos: '(UHT),' -> 'UHT'."""
    return t.strip("()[]{}.,;:!?¡¿\"'«»")


def _cap_first(word: str) -> str:
    """Primera letra en mayuscula, resto en minuscula ("IT'S" -> "It's")."""
    low = _safe_lower(word)
    for i, c in enumerate(low):
        if c.isalpha():
            # Si la letra original ya es mayuscula, se conserva ("İ" no pasa a "I").
            first = word[i] if word[i].isupper() else _safe_upper(c)
            return low[:i] + first + low[i + 1:]
    return low


def _title_word(word: str) -> str:
    """Inicial mayuscula en cada parte con guion y tras L'/D' ("MONT-PALAU" ->
    "Mont-Palau", "L'ESTIU" -> "L'Estiu")."""
    if _INITIALS.match(_core(word) + ("." if word.rstrip(",;:)").endswith(".") else "")):
        return "".join(_safe_upper(c) for c in word)   # S.A. -> S.A.
    out = []
    for p in re.split(r"([-.])", word):        # MONT-PALAU, DR.OETKER
        m = re.match(r"^([^\w]*)([A-Za-z])'(.+)$", p)
        if m:
            out.append(m.group(1) + _safe_upper(m.group(2)) + "'" + _cap_first(m.group(3)))
        else:
            out.append(_cap_first(p))
    return "".join(out)


def normalize_brand(brand: str | None) -> str | None:
    """Marca en mayusculas o minusculas -> inicial mayuscula en cada palabra."""
    if brand is None or text_mode(brand, MAX_MIXED_SHARE_BRAND) not in ("caps", "lower"):
        return brand
    tokens = _TOKEN.split(brand)
    # Si la marca ya tiene alguna palabra mixta ("Daff MRE"), sus palabras cortas en
    # mayusculas son siglas escritas a proposito: se conservan.
    has_mixed = any(_is_mixed_token(t) for t in tokens if t and not t.isspace())
    first = True
    for i, t in enumerate(tokens):
        if not t or t.isspace():
            continue
        if _is_mixed_token(t):
            first = False
            continue
        core = _core(t)
        if has_mixed and core.isupper() and 2 <= len(_cased(core)) <= 4:
            tokens[i] = t                       # "Daff MRE" -> "Daff MRE"
        elif not first and core.lower() in PARTICLES:
            tokens[i] = _safe_lower(t)
        elif core.isupper() and len(core) <= 3 and not re.search(r"[AEIOUÁÉÍÓÚÜY]", core):
            tokens[i] = t                       # sigla sin vocales: "KH", "SL"
        elif core.isupper() and "-" in core and all(len(p) <= 2 or p.isdigit() for p in core.split("-")):
            tokens[i] = t                       # siglas con guion: "WD-40", "AP-HP", "H-E-B"
        else:
            tokens[i] = _title_word(t)
        first = False
    return "".join(tokens)


def _lower_token(t: str, vit_mode: bool, extra=frozenset()) -> str:
    if _is_mixed_token(t):
        return t
    core = _core(t)
    up = core.upper()
    if (up in ACRONYMS or up in extra) and core == up:
        return t
    if _VIT_CODE.match(up) and core == up:
        return t
    if vit_mode and len(core) == 1 and core.isalpha() and core.lower() != "y":
        return "".join(_safe_upper(c) for c in t)
    return _safe_lower(t)


def _sentence(rest: str, extra=frozenset()) -> str:
    """Pasa a minusculas respetando siglas, codigos y letras de vitamina."""
    tokens = _TOKEN.split(rest)
    vit = False
    for i, t in enumerate(tokens):
        if not t or t.isspace():
            continue
        core = _core(t).lower()
        tokens[i] = _lower_token(t, vit, extra)
        if core in VITAMIN_WORDS:
            vit = True
        elif vit and not (len(core) == 1 or core in ("y", "e", "and", "et")):
            vit = False
    return "".join(tokens)


def _upper_first(s: str, orig: str | None = None) -> str:
    """Primera letra en mayuscula. Si en el texto original ya lo era, se conserva tal
    cual ("İSTANBUL" -> "İstanbul", no "Istanbul"). s y orig tienen la misma longitud."""
    if not s[:1].isalpha():
        return s
    if orig and orig[0].isupper():
        return orig[0] + s[1:]
    return _safe_upper(s[0]) + s[1:]


def normalize_name(name: str | None, brand: str | None = None,
                   extra_acronyms=frozenset()) -> str | None:
    """Nombre en mayusculas o minusculas -> tipo frase. Si empieza por la marca,
    esa parte toma la forma de normalize_brand(marca). extra_acronyms: siglas propias
    de la fuente que se conservan (p. ej. ACRONYMS_ES para AESAN)."""
    if name is None:
        return None
    mode = text_mode(name)
    if mode == "lower":
        return _upper_first(name)
    if mode != "caps":
        return name
    b = (brand or "").split(",")[0].strip()
    if b and len(b) < len(name) and name[:len(b)].casefold() == b.casefold() \
            and not name[len(b)].isalnum():
        nb = normalize_brand(name[:len(b)])
        return nb + _sentence(name[len(b):], extra_acronyms)
    return _upper_first(_sentence(name, extra_acronyms), name)
