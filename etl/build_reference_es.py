"""Juego de pruebas de referencia (Espana): productos en AESAN y en OFF Espana
cuyas cifras coinciden. USO INTERNO.

Por que: OFF es colaborativo y difiere de AESAN en ~15 % de productos en todos los
nutrientes. Este fichero solo guarda productos en los que las dos fuentes, una de
ellas oficial (AESAN), dan las mismas cifras. Sirve para tests con resultado
conocido, dentro de la tolerancia guardada en meta.criterion (no igualdad al decimal).

Entrada:
  * caloria_food.db  (plano AESAN, el de la app)
  * food_off_es.db   (plano OFF Espana; regimen sin_fibra: hidratos tal cual)
  * off_es.db        (silo OFF Espana: valores crudos tal como los da OFF)
Salida (por defecto db/food_off_ref_es.db; ODbL por derivar de OFF):
  * food      mismo contrato que caloria_food.db; valores ESPERADOS (los de AESAN).
  * food_fts  indice FTS5 igual que en caloria_food.db (para probar la busqueda).
  * off_input valores crudos de OFF con las claves de la API (product.nutriments),
              para probar la funcion de la app (offCarbsPer100g) y el saneado.
  * meta      licencias, criterio de coincidencia y recuentos.

Criterio (sobre los valores CRUDOS de OFF, sin redondeo): el producto entra si kcal, proteinas, grasas e hidratos estan en las dos
fuentes y coinciden, y si azucares, saturadas, sal y fibra coinciden cuando las dos
los traen. Coincidir = |a - b| <= max(tolerancia absoluta, 3 % del valor AESAN).

Uso:  python -I build_reference_es.py [--aesan ruta] [--off-flat ruta] [--off-silo ruta] [--out ruta]
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

MARKET = "Spain"   # canonical_product.market_country / meta.market_country de OFF Espana
REL_TOL = 0.03
# columna del plano -> (tolerancia absoluta, obligatoria en las dos fuentes)
CHECKS = {
    "caloriesPer100g":     (2.0, True),
    "proteinPer100g":      (0.5, True),
    "fatPer100g":          (0.5, True),
    "carbsPer100g":        (0.5, True),
    "sugarsPer100g":       (0.5, False),
    "saturatedFatPer100g": (0.2, False),
    "saltPer100g":         (0.1, False),
    "fiberPer100g":        (0.5, False),
}
FLAT_COLS = ("code, code_raw, name, name_norm, brand, caloriesPer100g, proteinPer100g, "
             "fatPer100g, carbsPer100g, sugarsPer100g, saturatedFatPer100g, saltPer100g, "
             "fiberPer100g, source, last_updated")
# codigo interno del silo -> clave de la API de OFF (product.nutriments)
OFF_KEYS = {
    "energy_kcal": "energy-kcal_100g", "energy_kj": "energy-kj_100g",
    "protein": "proteins_100g", "fat": "fat_100g",
    "carbohydrate_off_unverified": "carbohydrates_100g",
    "carbohydrate_total": "carbohydrates-total_100g",
    "sugars": "sugars_100g", "saturated_fat": "saturated-fat_100g",
    "salt": "salt_100g", "sodium": "sodium_100g", "fiber": "fiber_100g",
}


def agree(a, b, abs_tol):
    return abs(a - b) <= max(abs_tol, REL_TOL * abs(a))


# columna del plano -> clave cruda de la API de OFF
FLAT_TO_OFF = {
    "caloriesPer100g": "energy-kcal_100g", "proteinPer100g": "proteins_100g",
    "fatPer100g": "fat_100g", "carbsPer100g": "carbohydrates_100g",
    "sugarsPer100g": "sugars_100g", "saturatedFatPer100g": "saturated-fat_100g",
    "saltPer100g": "salt_100g", "fiberPer100g": "fiber_100g",
}


def off_value(raw, col):
    """Valor crudo de OFF para una columna del plano (kcal desde kJ si falta)."""
    v = raw.get(FLAT_TO_OFF[col])
    if col == "caloriesPer100g" and v is None and raw.get("energy-kj_100g") is not None:
        v = raw["energy-kj_100g"] / 4.184
    return v


def matches(aes, raw):
    """Compara AESAN (plano) con los valores CRUDOS de OFF. Devuelve None si
    coincide; si no, el nombre de la primera columna que falla."""
    for col, (tol, required) in CHECKS.items():
        a, b = aes[col], off_value(raw, col)
        if a is None or b is None:
            if required:
                return col + ":falta"
            continue
        if not agree(a, b, tol):
            return col
    return None


def main():
    db = common.DB_DIR
    ap = argparse.ArgumentParser()
    ap.add_argument("--aesan", default=os.path.join(db, "caloria_food.db"))
    ap.add_argument("--off-flat", default=os.path.join(db, "food_off_es.db"))
    ap.add_argument("--off-silo", default=os.path.join(db, "off_es.db"))
    ap.add_argument("--out", default=os.path.join(db, "food_off_ref_es.db"))
    args = ap.parse_args()

    if not os.path.basename(args.out).lower().startswith("food_off_ref_"):
        sys.exit("ABORTADO: la salida debe llamarse food_off_ref_*.db (deriva de OFF, ODbL).")
    ins = {os.path.abspath(p) for p in (args.aesan, args.off_flat, args.off_silo)}
    if os.path.abspath(args.out) in ins:
        sys.exit("ABORTADO: --out no puede ser una de las entradas.")
    if os.path.exists(args.out):
        try:
            chk = sqlite3.connect(f"file:{args.out}?mode=ro", uri=True)
            kind = chk.execute("SELECT value FROM meta WHERE key='kind'").fetchone()
            chk.close()
        except sqlite3.Error as e:
            sys.exit(f"ABORTADO: {args.out} existe y no es un juego de referencia ({e}).")
        if not kind or kind[0] != "reference_es":
            sys.exit(f"ABORTADO: {args.out} existe y no es un juego de referencia.")

    aes_c = common.connect_ro(args.aesan)
    off_c = common.connect_ro(args.off_flat)
    silo_c = common.connect_ro(args.off_silo)
    names = FLAT_COLS.replace(" ", "").split(",")

    def rows(conn):
        return {r[0]: dict(zip(names, r)) for r in conn.execute(f"SELECT {FLAT_COLS} FROM food")}

    aes = rows(aes_c)
    off = rows(off_c)
    sources = [r[0] for r in aes_c.execute("SELECT DISTINCT source FROM food")]
    regime = dict(off_c.execute("SELECT key, value FROM meta")).get("carbs_regime")
    if sources != ["AESAN"]:
        sys.exit(f"ABORTADO: {args.aesan} no es el plano AESAN (fuentes {sources}).")
    if regime != "sin_fibra":
        sys.exit(f"ABORTADO: {args.off_flat} no es un plano OFF con regimen sin_fibra ({regime}).")
    flat_market = dict(off_c.execute("SELECT key, value FROM meta")).get("market_country")
    silo_markets = [r[0] for r in silo_c.execute(
        "SELECT DISTINCT market_country FROM canonical_product")]
    silo_sources = [r[0] for r in silo_c.execute("SELECT source_id FROM source")]
    if flat_market != MARKET:
        sys.exit(f"ABORTADO: {args.off_flat} es del pais {flat_market!r}, no {MARKET!r}.")
    if silo_sources != ["OFF"] or silo_markets != [MARKET]:
        sys.exit(f"ABORTADO: {args.off_silo} no es el silo OFF de {MARKET} "
                 f"(fuentes {silo_sources}, paises {silo_markets}).")

    common_codes = sorted(set(aes) & set(off))

    # Valores crudos de OFF (antes de saneado y redondeo) de los comunes.
    raw_by_code = {off[c]["code_raw"]: c for c in common_codes}
    off_input = {c: {} for c in common_codes}
    q = """SELECT pi.raw_value, n.nutrient_code, n.amount
           FROM product_identifier pi
           JOIN source_record sr ON sr.product_id = pi.product_id AND sr.is_winner = 1
           JOIN product_nutrient n ON n.source_record_id = sr.source_record_id"""
    for raw, ncode, amount in silo_c.execute(q):
        c = raw_by_code.get(raw)
        if c is not None and ncode in OFF_KEYS:
            off_input[c][OFF_KEYS[ncode]] = amount
    # Productos de OFF sin ningun nutriente: quedan fuera por "falta" en matches().
    # Si NINGUN comun tiene valores, el cruce de codigos ha fallado: abortar.
    if common_codes and not any(off_input[c] for c in common_codes):
        sys.exit(f"ABORTADO: no se encontraron valores crudos en {args.off_silo}.")

    selected, reasons = [], {}
    for code in common_codes:
        why = matches(aes[code], off_input[code])
        if why is None:
            selected.append(code)
        else:
            reasons[why] = reasons.get(why, 0) + 1
    aes_c.close(); off_c.close(); silo_c.close()

    tmp = args.out + ".building"
    if os.path.exists(tmp):
        os.remove(tmp)
    out = sqlite3.connect(tmp)
    out.executescript(f"""
        CREATE TABLE food (
            code TEXT PRIMARY KEY, code_raw TEXT, name TEXT NOT NULL, name_norm TEXT NOT NULL,
            brand TEXT, caloriesPer100g INTEGER, proteinPer100g REAL, fatPer100g REAL,
            carbsPer100g REAL, sugarsPer100g REAL, saturatedFatPer100g REAL,
            saltPer100g REAL, fiberPer100g REAL, source TEXT, last_updated TEXT);
        CREATE INDEX idx_food_name_norm ON food (name_norm);
        CREATE TABLE off_input (
            code TEXT PRIMARY KEY REFERENCES food(code),
            off_code_raw TEXT NOT NULL,
            nutriments TEXT NOT NULL);   -- JSON con las claves de la API de OFF
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
    """)
    out.executemany(f"INSERT INTO food ({FLAT_COLS}) VALUES ({','.join('?' * len(names))})",
                    [tuple(aes[c][k] for k in names) for c in selected])
    out.executemany("INSERT INTO off_input VALUES (?,?,?)",
                    [(c, off[c]["code_raw"], json.dumps(off_input[c], sort_keys=True))
                     for c in selected])
    s_off, s_aes = common.SOURCES["OFF"], common.SOURCES["AESAN"]
    out.executemany("INSERT INTO meta VALUES (?,?)", [
        ("kind", "reference_es"),
        ("usage", "Uso interno. Tests con resultado conocido, dentro de la tolerancia de "
                  "criterion (no igualdad al decimal). Base derivada ODbL: si se "
                  "publica, debe ofrecerse bajo ODbL."),
        ("license", s_off["license_id"]),
        ("attribution", s_off["attribution_text"] + " | " + s_aes["attribution_text"]),
        ("expected_values", "food = valores de AESAN (oficiales) del plano caloria_food.db"),
        ("off_input", "valores crudos del silo off_es.db con las claves de la API de OFF"),
        ("carbs_regime", "sin_fibra (Espana): carbsPer100g esperado = carbohydrates_100g "
                         "salvo saneado"),
        ("criterion", json.dumps({"rel_tol": REL_TOL, "checks": CHECKS})),
        ("derived_from", ", ".join(os.path.basename(p) for p in
                                   (args.aesan, args.off_flat, args.off_silo))),
        ("generated_at", common.now_iso()),
        ("counts", json.dumps({"aesan": len(aes), "off": len(off),
                               "en_ambas": len(common_codes), "coinciden": len(selected),
                               "descartados_por": reasons}, sort_keys=True)),
    ])
    out.commit()
    # Mismo indice FTS5 que caloria_food.db (export_caloria.FTS).
    out.executescript("""
        CREATE VIRTUAL TABLE food_fts USING fts5(
            name, brand, content='food', content_rowid='rowid',
            tokenize='unicode61 remove_diacritics 2');
    """)
    out.execute("INSERT INTO food_fts(rowid, name, brand) "
                "SELECT rowid, name, IFNULL(brand,'') FROM food")
    out.commit()
    out.execute("VACUUM")
    out.close()
    os.replace(tmp, args.out)
    print(f"OK: {args.out}")
    print(f"  en ambas fuentes: {len(common_codes)}; coinciden: {len(selected)} "
          f"({100.0 * len(selected) / max(1, len(common_codes)):.1f} %)")
    print(f"  descartados por (primera columna que falla): {json.dumps(reasons, sort_keys=True)}")


if __name__ == "__main__":
    main()
