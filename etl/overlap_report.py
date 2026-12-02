r"""Informe de solapamiento entre la BD propietaria (AESAN) y un silo OFF.

Responde a: si escaneo un producto, ¿lo cubre ya mi BD propia o solo OFF?
Con estas cifras se decide si merece la pena mantener el silo OFF.

Compara por GTIN-14 normalizado:
  * GTIN en la BD propia (AESAN).
  * GTIN en el silo OFF indicado (--off).
  * Interseccion y "solo en OFF" (lo que OFF anadiria).

Uso:  python -I overlap_report.py --db ..\db\products.db --off ..\db\off_es.db
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from decimal import Decimal, InvalidOperation

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DEFAULT_DB, DB_DIR  # noqa: E402
import common  # noqa: E402
import gtin  # noqa: E402
import xlsx_reader  # noqa: E402


def norm_set(conn, where_source=None):
    q = """SELECT DISTINCT i.normalized_value
           FROM product_identifier i
           WHERE i.normalized_value IS NOT NULL"""
    if where_source:
        q += """ AND i.source_record_id IN
                 (SELECT source_record_id FROM source_record WHERE source_id = ?)"""
        return {r[0] for r in conn.execute(q, (where_source,))}
    return {r[0] for r in conn.execute(q)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--off", default=os.path.join(DB_DIR, "off_es.db"))
    ap.add_argument("--aesan-xlsx", default=None,
                    help="xlsx de AESAN para medir cobertura PONDERADA por cuota de mercado")
    args = ap.parse_args()

    prop = common.connect_ro(args.db)
    all_prop = norm_set(prop)
    aesan = norm_set(prop, "AESAN")

    print("== BD propietaria ==")
    print(f"  GTIN normalizados (total):      {len(all_prop)}")
    print(f"  ... aportados por AESAN:        {len(aesan)}")

    if not os.path.exists(args.off):
        print(f"\nNo existe el silo OFF ({args.off}); no se puede comparar.")
        return

    off = common.connect_ro(args.off)
    off_set = norm_set(off)
    mk = off.execute("SELECT market_country FROM canonical_product LIMIT 1").fetchone()
    print(f"\n== Silo OFF ({mk[0] if mk else '?'}) ==")
    print(f"  GTIN normalizados:              {len(off_set)}")

    inter = all_prop & off_set
    only_off = off_set - all_prop
    only_prop = all_prop - off_set
    aesan_in_off = aesan & off_set

    print("\n== Solapamiento (por GTIN-14) ==")
    print(f"  En propia Y en OFF:             {len(inter)}")
    print(f"  Solo en OFF (OFF anadiria):     {len(only_off)}")
    print(f"  Solo en propia:                 {len(only_prop)}")
    if off_set:
        print(f"  % de OFF ya cubierto por propia: {100.0*len(inter)/len(off_set):.1f}%")
    if aesan:
        print(f"  GTIN de AESAN tambien en OFF:   {len(aesan_in_off)} "
              f"({100.0*len(aesan_in_off)/len(aesan):.1f}% de AESAN)")

    total_union = len(all_prop | off_set)
    print("\n== Interpretacion ==")
    print(f"  Union total de GTIN:            {total_union}")
    if total_union:
        print(f"  OFF aporta (solo-OFF / union):  {100.0*len(only_off)/total_union:.1f}%")
    print("  OJO: estas cifras son por NUMERO de referencias de catalogo, NO por")
    print("  volumen de ventas. La cola larga de OFF pesa poco en escaneos reales.")

    if args.aesan_xlsx and os.path.exists(args.aesan_xlsx):
        print("\n== Cobertura PONDERADA por cuota de mercado (AESAN col 6) ==")
        rows = xlsx_reader.iter_rows(args.aesan_xlsx, 0)
        next(rows)
        total_share = 0.0
        share_in_off = 0.0
        for r in rows:
            try:
                share = float(str(r[6])) if r[6] is not None else 0.0
            except (ValueError, TypeError):
                share = 0.0
            total_share += share
            ean = r[7]
            if ean is None:
                continue
            s = str(ean).strip()
            try:
                if s.replace(".", "").isdigit():
                    s = str(int(Decimal(s)))
            except InvalidOperation:
                pass
            nv = gtin.normalize(s).normalized_value
            if nv and nv in off_set:
                share_in_off += share
        print(f"  Suma de cuota de mercado de AESAN: {total_share:.1f}% "
              "(= cuota del mercado espanol que cubre la BD propia via AESAN)")
        if total_share:
            print(f"  ... de esa cuota, tambien en OFF: {100.0*share_in_off/total_share:.1f}%")
            print(f"  ... exclusiva de la propia (no en OFF): "
                  f"{100.0*(total_share-share_in_off)/total_share:.1f}%")
        print("  LECTURA: por VOLUMEN de ventas, la BD propia cubre ~la cuota anterior")
        print("  de los escaneos; OFF aporta sobre todo la cola larga y productos post-2022.")


if __name__ == "__main__":
    main()
