"""Perfila el dump de OFF por PAIS, para planificar la Fase 2 multi-pais de CalorIA.

Para cada pais objetivo cuenta: nº de productos, nº con kcal utilizable (kcal
directa en [0,900] o kJ convertible) y estima el tamano del .db plano (formato
`food`, ~0,35 KB/producto medido sobre caloria_food.db). Ademas lista los 20
paises con mas productos del dump.

Uso:  python -I profile_off_countries.py <ruta_csv_gz>
"""
from __future__ import annotations

import csv
import gzip
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

csv.field_size_limit(50 * 1024 * 1024)

TARGETS = {
    "ES (Espana)":        "en:spain",
    "FR (Francia)":       "en:france",
    "DE (Alemania)":      "en:germany",
    "IT (Italia)":        "en:italy",
    "UK (Reino Unido)":   "en:united-kingdom",
    "US (Estados Unidos)": "en:united-states",
}
KB_POR_PRODUCTO = 0.35  # formato plano `food` (medido: 8,4 MB / 29.542 productos ~ 0,30; +FTS)


def kcal_usable(kcal_s, kj_s):
    try:
        if kcal_s:
            v = float(kcal_s)
            if 0 <= v <= 900:
                return True
    except ValueError:
        pass
    try:
        if kj_s:
            v = float(kj_s) / 4.184
            if 0 <= v <= 900:
                return True
    except ValueError:
        pass
    return False


def main(gz):
    with gzip.open(gz, "rt", encoding="utf-8", newline="") as fh:
        header = next(csv.reader(fh, delimiter="\t", quoting=csv.QUOTE_NONE))
    ct_i = header.index("countries_tags")
    kcal_i = header.index("energy-kcal_100g")
    kj_i = header.index("energy-kj_100g")
    maxi = max(ct_i, kcal_i, kj_i)

    target_tags = set(TARGETS.values())
    total = {t: 0 for t in target_tags}
    withkcal = {t: 0 for t in target_tags}
    all_countries = Counter()
    n = 0
    with gzip.open(gz, "rt", encoding="utf-8", newline="") as fh:
        r = csv.reader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)
        next(r)
        for row in r:
            n += 1
            if len(row) <= maxi:
                continue
            tags = [t.strip() for t in row[ct_i].split(",") if t.strip()]
            uk = kcal_usable(row[kcal_i], row[kj_i])
            for t in tags:
                if t.startswith("en:"):
                    all_countries[t] += 1
                if t in target_tags:
                    total[t] += 1
                    if uk:
                        withkcal[t] += 1
            if n % 1_000_000 == 0:
                print(f"  ...{n} filas")

    print(f"\nTotal filas OFF: {n}\n")
    print("== Paises objetivo ==")
    print(f"{'Pais':22} {'productos':>10} {'con kcal':>10} {'% kcal':>7} {'~.db':>9}")
    for label, tag in TARGETS.items():
        tot = total[tag]
        wk = withkcal[tag]
        pct = (100.0 * wk / tot) if tot else 0.0
        mb = tot * KB_POR_PRODUCTO / 1024.0
        print(f"{label:22} {tot:>10} {wk:>10} {pct:>6.1f}% {mb:>7.1f} MB")

    print("\n== Top 20 paises del dump (por nº de productos) ==")
    for tag, c in all_countries.most_common(20):
        mb = c * KB_POR_PRODUCTO / 1024.0
        print(f"  {tag:28} {c:>9}  (~{mb:.1f} MB)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Uso: python -I profile_off_countries.py <ruta_csv_gz>")
        sys.exit(2)
    main(sys.argv[1])
