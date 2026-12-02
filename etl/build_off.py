r"""Construye un SILO ODbL separado de Open Food Facts por pais: off_<iso>.db.

AISLAMIENTO JURIDICO (ODbL): este script crea y escribe UNICAMENTE el silo OFF
indicado. Nunca lee ni escribe products.db. Cada off_<iso>.db es una base DERIVADA
de OFF (filtrada por pais y normalizada); si se publica, debe ofrecerse bajo ODbL.
Uso interno: un silo por pais, nunca se fusionan entre si ni con la BD propietaria.
La federacion se hace en tiempo de consulta (query_barcode.py), no aqui.

Lee el dump CSV.gz en streaming (sin descomprimir a disco), filtra productos
vendidos en el pais pedido (--country: etiqueta exacta en:<pais> de countries_tags),
deduplica por GTIN-14 (gana last_modified_t mas reciente) y carga con el mismo
esquema que la BD propietaria.

Uso:  python -I build_off.py <ruta_csv_gz> [--country spain] [--db ..\db\off_es.db] [--limit N]
      --country: etiqueta OFF sin prefijo (spain, france, germany, united-states...).
      Sin --db, el destino es db/off_<iso>.db si el pais esta en COUNTRY_ISO.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gtin  # noqa: E402
import nutrients  # noqa: E402
import common  # noqa: E402

csv.field_size_limit(50 * 1024 * 1024)
BATCH = 20000


# Etiqueta OFF (sin "en:") -> codigo ISO 3166-1 alfa-2 para el nombre del fichero.
COUNTRY_ISO = {
    "spain": "es", "france": "fr", "germany": "de", "italy": "it",
    "portugal": "pt", "united-kingdom": "gb", "united-states": "us",
    "belgium": "be", "netherlands": "nl", "switzerland": "ch", "austria": "at",
    "canada": "ca", "mexico": "mx", "australia": "au", "ireland": "ie",
    "poland": "pl", "sweden": "se", "denmark": "dk", "norway": "no",
    "romania": "ro", "japan": "jp", "brazil": "br", "russia": "ru",
    "morocco": "ma", "india": "in", "czech-republic": "cz", "finland": "fi",
    "bulgaria": "bg", "saudi-arabia": "sa", "argentina": "ar", "new-zealand": "nz",
    "greece": "gr", "singapore": "sg", "hungary": "hu", "turkey": "tr",
    "lithuania": "lt", "thailand": "th", "luxembourg": "lu", "south-africa": "za",
}


def country_tag(country: str) -> str:
    c = (country or "").strip().lower()
    return c if c.startswith("en:") else "en:" + c


def market_label(tag: str) -> str:
    # "en:united-states" -> "United States"; "en:spain" -> "Spain" (igual que antes)
    return tag[3:].replace("-", " ").title()


def in_country(countries_tags: str, tag: str) -> bool:
    # Coincidencia EXACTA de etiqueta (evita que en:united-states capture
    # en:united-states-minor-outlying-islands).
    return tag in (t.strip() for t in (countries_tags or "").lower().split(","))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gz")
    ap.add_argument("--country", default="spain",
                    help="etiqueta OFF del pais sin prefijo: spain, france, germany...")
    ap.add_argument("--db", default=None,
                    help="por defecto db/off_<iso>.db segun COUNTRY_ISO")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--release", default="2026-11-30")
    ap.add_argument("--retrieved", default=None,
                    help="por defecto se lee del manifest.json de OFF")
    args = ap.parse_args()
    if not os.path.isfile(args.gz):
        sys.exit(f"ABORTADO: no existe el volcado {args.gz}")

    tag = country_tag(args.country)
    market = market_label(tag)
    if args.db is None:
        iso = COUNTRY_ISO.get(tag[3:])
        if not iso:
            sys.exit(f"ABORTADO: '{tag[3:]}' no esta en COUNTRY_ISO; indica --db explicitamente.")
        args.db = os.path.join(common.DB_DIR, f"off_{iso}.db")
    print(f"Pais: {tag} ({market}) -> {args.db}")

    if args.retrieved is None:
        manifest = os.path.join(common.DATA_DIR, "raw", "off", args.release, "manifest.json")
        args.retrieved = common.read_manifest_field(manifest, "retrieved_at") or args.release

    # Guard de aislamiento: nunca sobrescribir una BD que contenga fuentes != OFF
    # (p.ej. products.db). Solo se permite crear nueva o regenerar un silo OFF.
    if os.path.exists(args.db):
        import sqlite3
        try:
            chk = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
            srcs = [r[0] for r in chk.execute("SELECT DISTINCT source_id FROM source")]
            prev = chk.execute("SELECT market_country FROM canonical_product LIMIT 1").fetchone()
            chk.close()
        except sqlite3.Error as e:
            # Ante cualquier duda sobre el contenido del destino, NO borrar.
            sys.exit(f"ABORTADO: no se pudo comprobar el contenido de {args.db} ({e}); "
                     "no se borra por seguridad. Elige otro --db o revisa el fichero.")
        if any(s != "OFF" for s in srcs):
            sys.exit(f"ABORTADO: {args.db} contiene fuentes {srcs}, no solo OFF. "
                     "build_off.py solo escribe el silo OFF; elige otro --db.")
        if prev and prev[0] != market:
            sys.exit(f"ABORTADO: {args.db} es el silo de '{prev[0]}', no de '{market}'. "
                     "Elige otro --db para no sobrescribir otro pais.")
    os.makedirs(os.path.dirname(os.path.abspath(args.db)), exist_ok=True)

    # Se construye en un fichero temporal y solo al final sustituye al destino:
    # si algo falla, el silo anterior sigue intacto.
    final_db = args.db
    args.db = final_db + ".building"
    if os.path.exists(args.db):
        os.remove(args.db)

    conn = common.connect(args.db, build_mode=True)
    common.apply_schema(conn)
    common.register_source(conn, "OFF", last_license_review="2026-11-05",
                           policy_version=args.release)
    cur = conn.cursor()

    # localizar columnas
    with gzip.open(args.gz, "rt", encoding="utf-8", newline="") as fh:
        header = next(csv.reader(fh, delimiter="\t", quoting=csv.QUOTE_NONE))
    idx = {name: (header.index(name) if name in header else None) for name in (
        ["code", "product_name", "brands", "categories_tags", "countries_tags",
         "ingredients_text", "serving_size", "last_modified_t"] + list(nutrients.OFF_COLUMNS))}

    # Fase 1: staging de productos de Espana
    cur.executescript("""
        DROP TABLE IF EXISTS stg_off;
        CREATE TABLE stg_off (
            code TEXT, gtin_norm TEXT, gtin_scheme TEXT, checksum_valid INTEGER,
            canon_key TEXT, last_modified TEXT, product_name TEXT, brands TEXT,
            categories TEXT, ingredients TEXT, serving TEXT, nutr_json TEXT
        );
    """)
    import json
    n = 0
    buf = []
    with gzip.open(args.gz, "rt", encoding="utf-8", newline="") as fh:
        r = csv.reader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)
        next(r)
        maxidx = max(i for i in idx.values() if i is not None)
        for row in r:
            if len(row) <= maxidx:
                continue
            if not in_country(row[idx["countries_tags"]], tag):
                continue
            code = (row[idx["code"]] or "").strip()
            if not code:
                continue
            gn = gtin.normalize(code)
            gnorm = gn.normalized_value
            cleaned = gtin.clean(code)
            if gnorm:
                canon_key = gnorm
            elif cleaned.isdigit():
                canon_key = "RAW:" + cleaned
            else:
                canon_key = "OFF:" + code
            nutr = {}
            for col, (ncode, unit) in nutrients.OFF_COLUMNS.items():
                j = idx.get(col)
                if j is not None and j < len(row):
                    val = (row[j] or "").strip()
                    if val:
                        try:
                            nutr[ncode] = (float(val), unit)
                        except ValueError:
                            pass
            buf.append((
                code, gnorm, gn.scheme,
                (1 if gn.checksum_valid else 0) if gn.checksum_valid is not None else None,
                canon_key, (row[idx["last_modified_t"]] or "").strip(),
                _clip(row[idx["product_name"]]), _clip(row[idx["brands"]]),
                _clip(row[idx["categories_tags"]]), _clip(row[idx["ingredients_text"]]),
                _clip(row[idx["serving_size"]]), json.dumps(nutr, ensure_ascii=False),
            ))
            n += 1
            if len(buf) >= BATCH:
                cur.executemany("INSERT INTO stg_off VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", buf)
                buf = []
            if args.limit and n >= args.limit:
                break
    if buf:
        cur.executemany("INSERT INTO stg_off VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", buf)
    conn.commit()
    cur.execute("CREATE INDEX idx_stgoff_canon ON stg_off (canon_key)")
    conn.commit()
    print(f"OFF {market} en staging: {n} filas")
    if n == 0:
        conn.close()
        os.remove(args.db)
        sys.exit(f"ABORTADO: 0 productos con la etiqueta {tag}; revisa --country.")

    # Fase 2: ganador por canon_key (last_modified mas reciente)
    cur.execute("""
        CREATE TEMP TABLE off_winner AS
        SELECT rowid AS rid FROM (
            SELECT rowid,
                   ROW_NUMBER() OVER (PARTITION BY canon_key
                       ORDER BY CAST(NULLIF(last_modified,'') AS INTEGER) DESC, rowid DESC) rn
            FROM stg_off
        ) WHERE rn = 1
    """)
    conn.commit()

    now = common.now_iso()
    rows = cur.execute("""
        SELECT s.rowid, s.code, s.gtin_norm, s.gtin_scheme, s.checksum_valid,
               s.last_modified, s.product_name, s.brands, s.categories,
               s.ingredients, s.serving, s.nutr_json
        FROM off_winner w JOIN stg_off s ON s.rowid = w.rid
    """).fetchall()

    ins = conn.cursor()
    assert_rows, id_rows, nutr_rows = [], [], []
    loaded = 0
    for (rid, code, gnorm, gscheme, cksum, last_mod, name, brands, cats,
         ingredients, serving, nutr_json) in rows:
        ins.execute("""INSERT INTO canonical_product
            (product_type, canonical_name, name_lang, brand, category,
             market_country, status, created_at, updated_at)
            VALUES ('food', ?, NULL, ?, ?, ?, 'active', ?, ?)""",
            (name, _first_brand(brands), cats, market, now, now))
        pid = ins.lastrowid
        ins.execute("""INSERT INTO source_record
            (source_id, source_native_id, retrieved_at, source_version,
             source_updated_at, product_id, is_winner)
            VALUES ('OFF', ?, ?, ?, ?, ?, 1)""",
            (code, args.retrieved, args.release, last_mod, pid))
        sr_id = ins.lastrowid
        id_rows.append((pid, gscheme or "UNKNOWN", code, gnorm, cksum, sr_id))
        if name:
            assert_rows.append((pid, "name", None, name, name, sr_id, 1))
        if brands:
            assert_rows.append((pid, "brand", None, _first_brand(brands), brands, sr_id, 1))
        if ingredients:
            assert_rows.append((pid, "ingredients", None, ingredients, ingredients, sr_id, 1))
        if serving:
            assert_rows.append((pid, "serving_size", None, serving, serving, sr_id, 1))
        import json as _j
        for ncode, (amount, unit) in _j.loads(nutr_json).items():
            nutr_rows.append((pid, ncode, nutrients.label(ncode), amount, unit,
                              "per_100g_or_ml", sr_id))
        loaded += 1
        if len(id_rows) >= BATCH:
            _flush(ins, id_rows, assert_rows, nutr_rows); id_rows, assert_rows, nutr_rows = [], [], []
    _flush(ins, id_rows, assert_rows, nutr_rows)
    conn.commit()
    print(f"OFF productos canonicos (tras dedup): {loaded}")

    cur.execute("DROP TABLE IF EXISTS stg_off")
    conn.commit()
    common.apply_indexes(conn)
    print("  VACUUM...")
    conn.execute("VACUUM;")
    conn.commit()
    conn.close()
    os.replace(args.db, final_db)
    print(f"OK. Silo OFF ({market}) en {final_db}")


def _clip(v, maxlen=20000):
    if v is None:
        return None
    s = str(v).strip()
    return (s[:maxlen] if s else None)


def _first_brand(brands):
    if not brands:
        return None
    return brands.split(",")[0].strip() or None


def _flush(cur, id_rows, assert_rows, nutr_rows):
    if id_rows:
        cur.executemany("""INSERT INTO product_identifier
            (product_id, scheme, raw_value, normalized_value, checksum_valid, source_record_id)
            VALUES (?,?,?,?,?,?)""", id_rows)
    if assert_rows:
        cur.executemany("""INSERT INTO attribute_assertion
            (product_id, field_name, lang, normalized_value, raw_value,
             source_record_id, selected_as_canonical) VALUES (?,?,?,?,?,?,?)""", assert_rows)
    if nutr_rows:
        cur.executemany("""INSERT INTO product_nutrient
            (product_id, nutrient_code, nutrient_name, amount, unit, basis, source_record_id)
            VALUES (?,?,?,?,?,?,?)""", nutr_rows)


if __name__ == "__main__":
    main()
