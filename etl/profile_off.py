"""Perfilado del dump CSV de Open Food Facts ANTES de cargar el silo.

Lee el .gz en streaming (sin descomprimir a disco). Informa de:
  * Cabecera y localizacion de columnas clave.
  * Parseo: nº de campos por fila frente a la cabecera, con quoting por defecto y
    con QUOTE_NONE (decide los ajustes del parser para TSV de OFF).
  * Tag(s) de pais para Espana: cuenta countries_tags que contienen 'spain'/'espa'.
  * De los productos de Espana: longitudes de code + checksum tras padding;
    duplicados por GTIN-14.

Uso:  python -I profile_off.py <ruta_csv_gz> [--max N]
"""
from __future__ import annotations

import argparse
import csv
import gzip
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gtin  # noqa: E402

csv.field_size_limit(50 * 1024 * 1024)

NUTR_COLS = ["energy-kcal_100g", "energy-kj_100g", "fat_100g", "saturated-fat_100g",
             "carbohydrates_100g", "sugars_100g", "fiber_100g", "proteins_100g",
             "salt_100g", "sodium_100g"]
KEY_COLS = ["code", "product_name", "brands", "categories_tags", "countries_tags",
            "countries", "ingredients_text", "serving_size"]


def is_spain(countries_tags: str) -> bool:
    t = (countries_tags or "").lower()
    return "en:spain" in t or ":espa" in t or t == "spain" or "spain" in t.split(",")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gz")
    ap.add_argument("--max", type=int, default=0, help="limitar filas (0 = todas)")
    args = ap.parse_args()

    with gzip.open(args.gz, "rt", encoding="utf-8", newline="") as fh:
        header = next(csv.reader(fh, delimiter="\t", quoting=csv.QUOTE_NONE))
    ncol = len(header)
    print(f"Columnas en cabecera: {ncol}")
    col = {name: (header.index(name) if name in header else None)
           for name in KEY_COLS + NUTR_COLS}
    for k, v in col.items():
        print(f"  {k}: {'col '+str(v) if v is not None else 'NO ENCONTRADA'}")
    print()

    # Comparar parseo por defecto vs QUOTE_NONE (campos por fila != cabecera)
    for mode, kwargs in (("default", {}), ("QUOTE_NONE", {"quoting": csv.QUOTE_NONE})):
        bad = 0
        total = 0
        with gzip.open(args.gz, "rt", encoding="utf-8", newline="") as fh:
            r = csv.reader(fh, delimiter="\t", **kwargs)
            next(r)
            for row in r:
                total += 1
                if len(row) != ncol:
                    bad += 1
                if args.max and total >= args.max:
                    break
        print(f"Parseo {mode}: {bad}/{total} filas con nº de campos != {ncol} "
              f"({100.0*bad/total:.3f}%)")
    print()

    # Perfil de productos de Espana (con QUOTE_NONE)
    ct_idx = col["countries_tags"]
    code_idx = col["code"]
    es = 0
    total = 0
    length_total = Counter()
    length_valid = Counter()
    gtin_counter = Counter()
    spain_tag_samples = Counter()
    with gzip.open(args.gz, "rt", encoding="utf-8", newline="") as fh:
        r = csv.reader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)
        next(r)
        for row in r:
            total += 1
            if len(row) <= max(ct_idx, code_idx):
                continue
            ct = row[ct_idx]
            if is_spain(ct):
                es += 1
                for tag in ct.split(","):
                    if "spa" in tag.lower() or "espa" in tag.lower():
                        spain_tag_samples[tag.strip()] += 1
                code = (row[code_idx] or "").strip()
                n = gtin.normalize(code) if code else None
                if n and n.normalized_value:
                    length_total[n.original_length] += 1
                    if gtin.gtin_checksum_valid(code.rjust(14, "0")):
                        length_valid[n.original_length] += 1
                    gtin_counter[n.normalized_value] += 1
            if total % 1_000_000 == 0:
                print(f"  ...{total} filas, {es} de Espana")
            if args.max and total >= args.max:
                break

    print(f"\nTotal filas: {total}; productos Espana: {es}")
    print("Tags de pais que casan con Espana (top):")
    for tag, c in spain_tag_samples.most_common(10):
        print(f"  {tag!r}: {c}")
    print("Longitud code (Espana): total / checksum_ok / %")
    for L in sorted(length_total):
        t = length_total[L]; v = length_valid[L]
        print(f"  len {L:>2}: {t:>7} / {v:>7} / {100.0*v/t:6.2f}%")
    dup = sum(1 for g, c in gtin_counter.items() if c > 1)
    print(f"GTIN-14 duplicados (Espana): {dup}")


if __name__ == "__main__":
    main()
