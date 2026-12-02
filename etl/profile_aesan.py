"""Perfilado del Excel de AESAN ANTES de cargar.

Informa de:
  * Nombres de las hojas.
  * Cabecera real (fila 1) y numero de filas de datos.
  * Muestra de las primeras filas.
  * Columna(s) candidatas a EAN: como vienen los codigos (entero/float/exp),
    longitudes y checksum tras rellenar a 14 (usando Decimal, no float).
  * EAN duplicados dentro de AESAN.

Uso:  python -I profile_aesan.py <ruta_xlsx>
"""
from __future__ import annotations

import os
import sys
from collections import Counter
from decimal import Decimal, InvalidOperation

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gtin  # noqa: E402
import xlsx_reader  # noqa: E402


def ean_from_cell(val):
    """Devuelve el EAN como cadena de digitos, tratando numeros con Decimal."""
    if val is None:
        return ""
    s = str(val).strip()
    if not s:
        return ""
    # Si viene como numero (posible notacion cientifica), normalizar via Decimal.
    if any(c in s for c in ".eE") or s.isdigit():
        try:
            d = Decimal(s)
            if d == d.to_integral_value():
                return str(int(d))
        except InvalidOperation:
            pass
    return s


def main(path):
    print("== Hojas ==")
    names = xlsx_reader.sheet_names(path)
    for i, n in enumerate(names):
        print(f"  [{i}] {n}")
    print()

    rows = xlsx_reader.iter_rows(path, 0)
    header = next(rows)
    print(f"== Cabecera (hoja 0: {names[0]}), {len(header)} columnas ==")
    for i, h in enumerate(header):
        print(f"  col {i}: {h!r}")
    print()

    # Heuristica: localizar columna EAN por nombre
    ean_col = None
    for i, h in enumerate(header):
        if h and ("ean" in h.lower() or "barra" in h.lower() or "codigo" in h.lower()
                  or "gtin" in h.lower()):
            ean_col = i
            print(f"  -> columna EAN candidata: col {i} ({h!r})")
    print()

    n = 0
    samples = []
    length_total = Counter()
    length_valid = Counter()
    raw_forms = Counter()
    ean_counter = Counter()
    for row in rows:
        n += 1
        if len(samples) < 5:
            samples.append(row)
        if ean_col is not None and ean_col < len(row):
            raw = row[ean_col]
            raw_forms[_form(raw)] += 1
            e = ean_from_cell(raw)
            if e:
                ean_counter[e] += 1
                if e.isdigit() and 6 <= len(e) <= 14:
                    length_total[len(e)] += 1
                    if gtin.gtin_checksum_valid(e.rjust(14, "0")):
                        length_valid[len(e)] += 1
    print(f"== Filas de datos: {n} ==\n")
    print("== Muestra de filas ==")
    for s in samples:
        print(" ", s)
    print()

    if ean_col is not None:
        print("== Formas del valor EAN (como viene en la celda) ==")
        for form, c in raw_forms.most_common():
            print(f"  {form}: {c}")
        print("== Longitud EAN: total / checksum_ok_tras_pad / % ==")
        for L in sorted(length_total):
            t = length_total[L]; v = length_valid[L]
            print(f"  len {L:>2}: {t:>7} / {v:>7} / {100.0*v/t:6.2f}%")
        dup = sum(1 for g, c in ean_counter.items() if c > 1)
        print(f"== EAN duplicados dentro de AESAN: {dup} valores ==")
        for g, c in ean_counter.most_common(5):
            if c > 1:
                print(f"  {g!r}: {c}")


def _form(val):
    if val is None:
        return "None/vacio"
    s = str(val)
    if "E" in s or "e" in s:
        return "cientifica (e)"
    if "." in s:
        return "con decimales"
    if s.isdigit():
        return "entero"
    return "texto"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Uso: python -I profile_aesan.py <ruta_xlsx>")
        sys.exit(2)
    main(sys.argv[1])
