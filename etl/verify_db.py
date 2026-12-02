"""Verificacion de la BD construida (evidencias reales, no estimaciones).

Comprueba:
  * PRAGMA integrity_check y foreign_key_check.
  * Conteos por tabla y por fuente (medidos de la BD).
  * Distribucion de esquemas de identificador y % checksum invalido.
  * Round-trip: toma N identificadores al azar y los busca por barcode,
    comprobando que devuelven su producto.
  * Productos sin ningun identificador y sin nutrientes (sanidad).
  * Tamano del fichero.

Uso:  python -I verify_db.py [--db ruta.db] [--samples 50]
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gtin  # noqa: E402
import nutrients  # noqa: E402
from common import DEFAULT_DB  # noqa: E402
import common  # noqa: E402


SYSTEMIC_MIN_N = 20  # minimo de valores para declarar un fallo sistematico


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--samples", type=int, default=50)
    args = ap.parse_args()

    conn = common.connect_ro(args.db)
    cur = conn.cursor()
    ok = True

    print("== integrity_check ==")
    res = cur.execute("PRAGMA integrity_check").fetchall()
    print(" ", res[0][0])
    ok &= (res == [("ok",)])

    print("== foreign_key_check ==")
    fk = cur.execute("PRAGMA foreign_key_check").fetchall()
    print(f"  violaciones: {len(fk)}")
    if fk:
        ok = False
        for row in fk[:10]:
            print("   ", row)

    print("== conteos por tabla ==")
    for t in ("source", "source_record", "canonical_product", "product_identifier",
              "attribute_assertion", "product_nutrient", "product_asset"):
        c = cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        print(f"  {t:22}: {c}")

    print("== source_record por fuente / ganadores ==")
    for sid, tot, win in cur.execute(
        "SELECT source_id, COUNT(*), SUM(is_winner) FROM source_record GROUP BY source_id"):
        print(f"  {sid}: {tot} registros, {win} ganadores")

    print("== linaje de la fusion ==")
    n_cp = cur.execute("SELECT COUNT(*) FROM canonical_product").fetchone()[0]
    sr_null = cur.execute(
        "SELECT COUNT(*) FROM source_record WHERE product_id IS NULL").fetchone()[0]
    sr_distinct = cur.execute(
        "SELECT COUNT(DISTINCT product_id) FROM source_record").fetchone()[0]
    # Un ganador por (fuente, producto): cada fuente aporta un registro canonico.
    bad_winner = cur.execute("""SELECT COUNT(*) FROM (
        SELECT source_id, product_id FROM source_record
        GROUP BY source_id, product_id HAVING SUM(is_winner) != 1)""").fetchone()[0]
    print(f"  source_record sin product_id (linaje perdido): {sr_null}")
    print(f"  productos distintos en source_record: {sr_distinct} (canonical_product: {n_cp})")
    print(f"  (fuente,producto) sin exactamente 1 ganador: {bad_winner}")
    ok &= (sr_null == 0)
    ok &= (sr_distinct == n_cp)
    ok &= (bad_winner == 0)

    print("== esquemas de identificador ==")
    for sch, c in cur.execute(
        "SELECT scheme, COUNT(*) FROM product_identifier GROUP BY scheme ORDER BY COUNT(*) DESC"):
        print(f"  {sch}: {c}")
    norm = cur.execute(
        "SELECT COUNT(*) FROM product_identifier WHERE normalized_value IS NOT NULL").fetchone()[0]
    bad = cur.execute(
        "SELECT COUNT(*) FROM product_identifier WHERE normalized_value IS NOT NULL AND checksum_valid=0").fetchone()[0]
    if norm:
        print(f"  normalizados: {norm}, checksum invalido: {bad} ({100.0*bad/norm:.2f}%)")

    print("== sanidad ==")
    # No cuadratico: productos cuyo id no aparece en product_identifier.
    no_id = cur.execute("""SELECT COUNT(*) FROM canonical_product
        WHERE product_id NOT IN (SELECT product_id FROM product_identifier)""").fetchone()[0]
    no_nutr = cur.execute("""SELECT COUNT(*) FROM canonical_product
        WHERE product_id NOT IN (SELECT product_id FROM product_nutrient)""").fetchone()[0]
    # La unicidad que importa: ningun GTIN normalizado apunta a >1 producto.
    dup_norm = cur.execute("""SELECT COUNT(*) FROM (
        SELECT normalized_value FROM product_identifier
        WHERE normalized_value IS NOT NULL
        GROUP BY normalized_value HAVING COUNT(DISTINCT product_id) > 1)""").fetchone()[0]
    print(f"  productos sin identificador: {no_id}")
    print(f"  productos sin nutrientes:   {no_nutr}")
    print(f"  GTIN normalizado en >1 producto: {dup_norm}")
    ok &= (dup_norm == 0)
    ok &= (no_id == 0)

    print("== nutrientes: unidad canonica ==")
    # Cada codigo debe tener una sola unidad y coincidir con la canonica.
    bad_unit = []
    for code, unit, c in cur.execute(
        "SELECT nutrient_code, unit, COUNT(*) FROM product_nutrient GROUP BY nutrient_code, unit"):
        canon = nutrients.CANONICAL_UNIT.get(code)
        if canon is None:
            bad_unit.append((code, unit, "(sin unidad canonica definida)", c))
        elif unit != canon:
            bad_unit.append((code, unit, canon, c))
    if bad_unit:
        for code, unit, canon, c in bad_unit:
            print(f"  FALLO {code}: {c} filas en '{unit}', canonica '{canon}'")
        ok = False
    else:
        print("  todas las unidades coinciden con la canonica")

    print("== nutrientes: rango fisico por (fuente, codigo) ==")
    # Fuera de rango: negativo; g>100; sodio>40 g; kcal>900; kJ>3800.
    # Una columna mayoritariamente fuera (error sistematico) FALLA; outliers se reportan.
    rng = cur.execute("""
        SELECT s.source_id, n.nutrient_code, COUNT(*) tot,
          SUM(CASE WHEN n.amount < 0
                    OR (n.unit='g' AND n.amount > 100)
                    OR (n.nutrient_code='sodium' AND n.amount > 40)
                    OR (n.nutrient_code='energy_kcal' AND n.amount > 900)
                    OR (n.nutrient_code='energy_kj' AND n.amount > 3800)
               THEN 1 ELSE 0 END) bad
        FROM product_nutrient n JOIN source_record s ON n.source_record_id=s.source_record_id
        GROUP BY s.source_id, n.nutrient_code
    """).fetchall()
    systemic = 0
    reported = 0
    for sid, code, tot, bad in rng:
        if bad == 0:
            continue
        pct = 100.0 * bad / tot
        # Con menos de SYSTEMIC_MIN_N valores un porcentaje no indica error sistematico.
        if pct > 20.0 and tot >= SYSTEMIC_MIN_N:
            print(f"  FALLO sistemico {sid}/{code}: {bad}/{tot} ({pct:.1f}%) fuera de rango")
            systemic += 1
        else:
            small = " (muestra pequena)" if tot < SYSTEMIC_MIN_N else ""
            print(f"  outliers {sid}/{code}: {bad}/{tot} ({pct:.2f}%) (datos de origen){small}")
            reported += 1
    if systemic:
        ok = False
    print(f"  columnas sistemicamente malas: {systemic}; con outliers aislados: {reported}")

    print(f"== round-trip ({args.samples} identificadores normalizados al azar) ==")
    sample = cur.execute("""SELECT product_id, raw_value, normalized_value
        FROM product_identifier WHERE normalized_value IS NOT NULL
        ORDER BY RANDOM() LIMIT ?""", (args.samples,)).fetchall()
    rt_ok = 0
    for product_id, raw, norm_val in sample:
        n = gtin.normalize(raw)
        found = cur.execute(
            "SELECT DISTINCT product_id FROM product_identifier WHERE normalized_value=?",
            (n.normalized_value,)).fetchall()
        if (product_id,) in found:
            rt_ok += 1
        else:
            print(f"  FALLO: raw={raw} norm={n.normalized_value} esperado pid={product_id} obtenido={found}")
    print(f"  round-trip correctos: {rt_ok}/{len(sample)}")
    ok &= (rt_ok == len(sample))

    size = os.path.getsize(args.db)
    print(f"== tamano BD ==\n  {size} bytes ({size/1024/1024:.1f} MB)")

    print("\nRESULTADO:", "OK" if ok else "NO OK")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
