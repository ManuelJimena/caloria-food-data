"""Consulta por codigo de barras (lo que hara la API/app).

Normaliza el codigo escaneado a GTIN-14 y busca el producto canonico, con sus
atributos, nutrientes y procedencia. Para 8 digitos, que no se expanden, busca
por raw_value.

Uso:
  python -I query_barcode.py <codigo> [--db ruta.db]
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gtin  # noqa: E402
from common import DEFAULT_DB  # noqa: E402
import common  # noqa: E402


def lookup(conn: sqlite3.Connection, code: str) -> list[dict]:
    conn.row_factory = sqlite3.Row
    n = gtin.normalize(code)
    if n.normalized_value:
        rows = conn.execute(
            "SELECT DISTINCT product_id FROM product_identifier WHERE normalized_value = ?",
            (n.normalized_value,),
        ).fetchall()
    else:
        # Fallback para codigos no normalizables (8-11 digitos, etc.): buscar por
        # el raw limpio y tambien por el raw tal cual lo escribio el usuario.
        cleaned = gtin.clean(code)
        rows = conn.execute(
            "SELECT DISTINCT product_id FROM product_identifier "
            "WHERE raw_value = ? OR raw_value = ?",
            (cleaned, code),
        ).fetchall()
    return [product_detail(conn, r["product_id"]) for r in rows]


def product_detail(conn: sqlite3.Connection, product_id: str) -> dict:
    conn.row_factory = sqlite3.Row
    p = conn.execute(
        "SELECT * FROM canonical_product WHERE product_id = ?", (product_id,)
    ).fetchone()
    ids = conn.execute(
        """SELECT scheme, raw_value, normalized_value, checksum_valid, derived
           FROM product_identifier WHERE product_id = ?""", (product_id,)
    ).fetchall()
    attrs = conn.execute(
        """SELECT field_name, normalized_value, selected_as_canonical
           FROM attribute_assertion WHERE product_id = ?
           ORDER BY selected_as_canonical DESC""", (product_id,)
    ).fetchall()
    nutr = conn.execute(
        """SELECT nutrient_code, nutrient_name, amount, unit, basis
           FROM product_nutrient WHERE product_id = ?""", (product_id,)
    ).fetchall()
    prov = conn.execute(
        """SELECT DISTINCT s.source_id, s.license_id, s.attribution_text,
                  sr.source_version, sr.source_native_id, sr.retrieved_at
           FROM source_record sr JOIN source s ON s.source_id = sr.source_id
           WHERE sr.source_record_id IN (
               SELECT source_record_id FROM product_identifier WHERE product_id = ?
               UNION SELECT source_record_id FROM attribute_assertion WHERE product_id = ?
               UNION SELECT source_record_id FROM product_nutrient WHERE product_id = ?
           )""", (product_id, product_id, product_id)
    ).fetchall()
    return {
        "product_id": product_id,
        "product": dict(p) if p else None,
        "identifiers": [dict(r) for r in ids],
        "attributes": [dict(r) for r in attrs],
        "nutrients": [dict(r) for r in nutr],
        "provenance": [dict(r) for r in prov],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("code")
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--off", default=None,
                    help="ruta a off_es.db (silo ODbL); se consulta por separado")
    args = ap.parse_args()

    # Federacion: la BD propietaria y el silo OFF se consultan por SEPARADO y los
    # resultados se devuelven etiquetados, nunca fusionados (aislamiento ODbL).
    out = {"query": args.code, "proprietary": [], "off": []}
    conn = common.connect_ro(args.db)
    out["proprietary"] = lookup(conn, args.code)
    if args.off and os.path.exists(args.off):
        off_conn = common.connect_ro(args.off)
        out["off"] = lookup(off_conn, args.code)
    out["matches_proprietary"] = len(out["proprietary"])
    out["matches_off"] = len(out["off"])
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
