# -*- coding: utf-8 -*-
"""Compone las bases de alimentos por país de CalorIA a partir de las salidas de la ETL (D-0009).

Es el paso que va entre la ETL de datos (proyecto BBDD: AESAN y volcados de Open Food Facts) y
'limpiar_bases.py'. Reproduce cómo se hicieron las 39 bases originales:

* Cada país = el plano de Open Food Facts de la ETL ('food_off_<iso>.db', tabla 'food' + FTS5).
* España = ese plano más AESAN ('caloria_food.db' de la ETL), con PRIORIDAD de AESAN en los códigos
  comunes (INSERT OR REPLACE). Las filas de AESAN no tienen 'carbs_quality'.
* 'meta': conserva la de OFF (licencia ODbL y atribución), quita la clave 'usage' ("uso interno", anterior a
  la decisión de distribuir las bases bajo la ODbL) y pone 'market_country' con el nombre del país en español
  (mismo mapa que limpiar_bases.py). En España añade 'meta_note': los recuentos heredados del plano de OFF
  describen solo sus filas.

Después hay que pasar 'limpiar_bases.py' (calidad, kcal y procedencia por fila).

Uso (solo biblioteca estándar; lee la ETL en solo lectura):
    python -I tools/bases/componer_bases.py --etl-db <BBDD>/db --salida <carpeta> [--paises es,ar] [--forzar]
"""
import argparse
import os
import re
import shutil
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from limpiar_bases import COUNTRY_NAMES  # noqa: E402

PLANO = re.compile(r"^food_off_([a-z]{2})\.db$")
COLUMNS = ("code, code_raw, name, name_norm, brand, caloriesPer100g, proteinPer100g, fatPer100g, carbsPer100g, "
           "sugarsPer100g, saturatedFatPer100g, saltPer100g, fiberPer100g, source, last_updated")


def compose(etl_db, cc, target):
    tmp = target + ".tmp"
    shutil.copyfile(os.path.join(etl_db, "food_off_%s.db" % cc), tmp)
    con = sqlite3.connect(tmp, isolation_level=None)
    try:
        con.execute("BEGIN")
        if cc == "es":
            con.execute("ATTACH DATABASE ? AS aesan", (os.path.join(etl_db, "caloria_food.db"),))
            con.execute("INSERT OR REPLACE INTO food (%s, carbs_quality) SELECT %s, NULL FROM aesan.food" % (COLUMNS, COLUMNS))
        # 'usage' decía «Uso interno»: las bases se distribuyen bajo la ODbL (opción A de D-0009, 02/12/2026).
        con.execute("DELETE FROM meta WHERE key = 'usage'")
        if cc == "es":
            con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('meta_note', ?)", (
                "carbs_quality, carbs_reasons, carbs_regime, carbs_rule, generated_at y text_case vienen del plano "
                "de OFF y describen solo sus filas, antes de añadir AESAN.",))
        con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('market_country', ?)", (COUNTRY_NAMES[cc],))
        con.execute("COMMIT")
        if cc == "es":
            con.execute("DETACH DATABASE aesan")
            # El índice FTS5 es de contenido externo: se reconstruye tras añadir AESAN.
            con.execute("INSERT INTO food_fts(food_fts) VALUES ('rebuild')")
        rows = con.execute("SELECT count(*) FROM food").fetchone()[0]
        if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError("quick_check")
        con.execute("VACUUM")
    except Exception:
        if con.in_transaction:
            con.execute("ROLLBACK")
        con.close()
        os.remove(tmp)
        raise
    con.close()
    os.replace(tmp, target)
    return rows


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--etl-db", required=True, help="carpeta db/ de la ETL (food_off_<iso>.db y caloria_food.db)")
    ap.add_argument("--salida", required=True)
    ap.add_argument("--paises", help="lista separada por comas (por defecto, todos los planos de la ETL)")
    ap.add_argument("--forzar", action="store_true")
    args = ap.parse_args(argv)
    etl_db, out = os.path.abspath(args.etl_db), os.path.abspath(args.salida)
    wanted = {p.strip().lower() for p in args.paises.split(",")} if args.paises else None
    countries = sorted(m.group(1) for f in os.listdir(etl_db) if (m := PLANO.match(f)))
    countries = [c for c in countries if (wanted is None or c in wanted)]
    missing = [c for c in countries if c not in COUNTRY_NAMES]
    if missing:
        sys.exit("países sin nombre en COUNTRY_NAMES: %s" % ", ".join(missing))
    if not countries:
        sys.exit("no hay planos food_off_<iso>.db en %s" % etl_db)
    os.makedirs(out, exist_ok=True)
    for cc in countries:
        target = os.path.join(out, "caloria_food_%s.db" % cc)
        if os.path.exists(target) and not args.forzar:
            sys.exit("ya existe %s; usa --forzar" % target)
        print("%s: %d filas" % (cc, compose(etl_db, cc, target)), flush=True)


if __name__ == "__main__":
    main()
