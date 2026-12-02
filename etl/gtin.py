"""Normalizacion y validacion de identificadores GTIN/EAN/UPC.

Reglas (ver data/deep-research-report.md):
  * Conservar siempre el valor original (raw).
  * No almacenar nunca como entero: los ceros a la izquierda son significativos.
  * GTIN-12 (UPC-A) y GTIN-13 (EAN-13) se normalizan a GTIN-14 con ceros a la
    izquierda SIN sustituir el valor original.
  * Los codigos de 8 digitos son ambiguos (EAN-8 != UPC-E). UPC-E es una forma
    comprimida de UPC-A, asi que rellenarlo a 14 da un GTIN incorrecto. Por eso
    NO se auto-expanden los codigos de 8 digitos: se guardan tal cual.
  * Se valida el digito de control (checksum GS1 modulo 10).
"""
from __future__ import annotations

from dataclasses import dataclass
import re

_NON_DIGIT = re.compile(r"[\s\-]")


@dataclass(frozen=True)
class NormalizedGTIN:
    raw: str
    scheme: str                 # 'GTIN-8','GTIN-12','GTIN-13','GTIN-14' o 'UNKNOWN'
    normalized_value: str | None  # GTIN-14 si procede, None si no normalizable
    checksum_valid: bool | None
    original_length: int


def _clean(raw: str) -> str:
    """Quita espacios y guiones. No altera el resto."""
    return _NON_DIGIT.sub("", raw.strip())


def clean(raw: str) -> str:
    """Version publica de _clean (para construir claves por raw en el ETL)."""
    return _clean(raw)


def is_digits(s: str) -> bool:
    return len(s) > 0 and s.isdigit()


def gtin_checksum_valid(code: str) -> bool:
    """Valida el digito de control GS1 (mod 10) de un codigo numerico.

    Vale para longitudes 8/12/13/14. El ultimo digito es el de control.
    El peso 3/1 se aplica de derecha a izquierda empezando por el digito
    anterior al de control.
    """
    if not is_digits(code) or len(code) < 2:
        return False
    body = code[:-1]
    check = int(code[-1])
    total = 0
    # De derecha a izquierda sobre el cuerpo: posicion 0 (la mas a la derecha) pesa 3.
    for i, ch in enumerate(reversed(body)):
        weight = 3 if i % 2 == 0 else 1
        total += int(ch) * weight
    computed = (10 - (total % 10)) % 10
    return computed == check


def normalize(raw: str) -> NormalizedGTIN:
    """Normaliza un codigo de barras alimentario (UPC/EAN/GTIN).

    Devuelve NormalizedGTIN. normalized_value solo se rellena para longitudes
    12/13/14 (y se valida checksum). Para 8 digitos se marca el esquema pero
    no se expande a GTIN-14 (ambiguedad EAN-8/UPC-E).
    """
    s = _clean(raw)

    if not is_digits(s):
        return NormalizedGTIN(raw=raw, scheme="UNKNOWN", normalized_value=None,
                              checksum_valid=None, original_length=len(s))

    length = len(s)

    if length == 8:
        # Un codigo de 8 digitos puede ser EAN-8 (checksum GS1 mod-10) o UPC-E
        # (forma comprimida de UPC-A, cuyo digito de control NO se calcula asi).
        # Por eso NO se expande a GTIN-14. Si pasa el checksum EAN-8 -> valido;
        # si no, puede ser UPC-E, asi que se deja checksum_valid como None (el
        # mod-10 no es aplicable), no como False.
        valid = gtin_checksum_valid(s)
        return NormalizedGTIN(raw=raw, scheme="GTIN-8", normalized_value=None,
                              checksum_valid=(True if valid else None),
                              original_length=8)

    if length in (12, 13, 14):
        valid = gtin_checksum_valid(s)
        scheme = {12: "GTIN-12", 13: "GTIN-13", 14: "GTIN-14"}[length]
        normalized = s.rjust(14, "0")
        return NormalizedGTIN(raw=raw, scheme=scheme, normalized_value=normalized,
                              checksum_valid=valid, original_length=length)

    # Otras longitudes: no normalizable con seguridad.
    return NormalizedGTIN(raw=raw, scheme="UNKNOWN", normalized_value=None,
                          checksum_valid=None, original_length=length)
