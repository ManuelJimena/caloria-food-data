"""Construye la BD propietaria (products.db) con AESAN (alimentos y bebidas
comercializados en Espana). AESAN es la UNICA fuente de products.db (FDC se
descarto del proyecto el 2026-12-01).

Crea la BD desde cero en un fichero temporal (<db>.building) y al terminar
sustituye a --db. Si --db ya existe, solo la sustituye si contiene
exclusivamente la fuente AESAN (nunca borra un silo OFF ni otra BD). Empareja por
GTIN-14: si un EAN se repite dentro de AESAN con otra forma (p. ej. ceros a la
izquierda), une la fila al mismo producto como registro NO ganador (is_winner=0,
sin afirmaciones canonicas). Un EAN identico repetido se omite y se cuenta.

Licencia AESAN: aviso legal del sitio -> reutilizacion comercial permitida con
atribucion y fecha; no copyleft. Ver register en common.SOURCES['AESAN'].

Uso:  python -I load_aesan.py <ruta_xlsx> --db ruta.db [--limit N]
"""
from __future__ import annotations

import argparse
import os
import sys
from decimal import Decimal, InvalidOperation

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gtin  # noqa: E402
import nutrients  # noqa: E402
import common  # noqa: E402
import xlsx_reader  # noqa: E402

BATCH = 20000

# Indices de columna (0-based) confirmados en profile_aesan.py
COL_CATEGORIA = 1
COL_SUBCATEGORIA = 3
COL_ANO = 4
COL_EAN = 7
COL_NOMBRE = 8
COL_FABRICANTE = 9
COL_MARCA = 10
COL_SUBMARCA = 11
COL_DENOMINACION = 12
COL_INGREDIENTES = 13
COL_PORCION = 14


def ean_to_str(val):
    if val is None:
        return ""
    s = str(val).strip()
    if not s:
        return ""
    if any(c in s for c in ".eE") or s.isdigit():
        try:
            d = Decimal(s)
            if d == d.to_integral_value():
                return str(int(d))
        except InvalidOperation:
            pass
    return s


def to_float(val):
    if val is None:
        return None
    s = str(val).strip().replace(",", ".")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def cell(row, idx):
    v = row[idx] if idx < len(row) else None
    if v is None:
        return None
    s = str(v).strip()
    return s if s else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("xlsx")
    ap.add_argument("--db", required=True,
                    help="fichero de destino; construir en uno nuevo y sustituir products.db tras verify_db OK")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--release", default="2022")
    ap.add_argument("--retrieved", default=None,
                    help="por defecto se lee del manifest.json de AESAN")
    args = ap.parse_args()
    if not os.path.isfile(args.xlsx):
        sys.exit(f"ABORTADO: no existe el fichero {args.xlsx}")

    manifest = os.path.join(common.DATA_DIR, "raw", "aesan", args.release, "manifest.json")
    if args.retrieved is None:
        args.retrieved = common.read_manifest_field(manifest, "retrieved_at")
        if not args.retrieved:
            sys.exit(f"No se pudo leer retrieved_at de {manifest}; pasa --retrieved")
    # Procedencia de ESTA release (no la de 2022 fijada en common.SOURCES).
    attribution = common.read_manifest_field(manifest, "attribution_text")
    dataset = common.read_manifest_field(manifest, "dataset")
    if not attribution or not dataset or not common.read_manifest_field(manifest, "last_updated"):
        sys.exit(f"ABORTADO: {manifest} debe tener attribution_text, dataset y last_updated "
                 f"de la release {args.release}.")

    # Guard: solo se sustituye una BD que contenga unicamente AESAN.
    if os.path.exists(args.db):
        import sqlite3
        try:
            chk = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
            srcs = [r[0] for r in chk.execute("SELECT DISTINCT source_id FROM source")]
            chk.close()
        except sqlite3.Error as e:
            sys.exit(f"ABORTADO: no se pudo comprobar el contenido de {args.db} ({e}); "
                     "no se borra por seguridad. Elige otro --db.")
        if any(s != "AESAN" for s in srcs):
            sys.exit(f"ABORTADO: {args.db} contiene fuentes {srcs}, no solo AESAN. "
                     "Elige otro --db (p. ej. un fichero nuevo).")
    os.makedirs(os.path.dirname(os.path.abspath(args.db)), exist_ok=True)

    # Construccion en fichero temporal; sustituye al destino solo al terminar bien.
    final_db = args.db
    args.db = final_db + ".building"
    if os.path.exists(args.db):
        os.remove(args.db)

    conn = common.connect(args.db, build_mode=True)
    common.apply_schema(conn)
    # Indices antes de cargar: la busqueda por GTIN-14 de cada fila los necesita
    # (29k filas; el coste de mantenerlos durante el INSERT es despreciable).
    common.apply_indexes(conn)
    common.register_source(conn, "AESAN", last_license_review="2026-11-05",
                           policy_version=args.release,
                           name=f"AESAN - {dataset} ({args.release})",
                           attribution_text=attribution)
    cur = conn.cursor()
    now = common.now_iso()

    n = 0
    matched_existing = 0
    dup_skipped = 0
    created_new = 0
    nutrient_rows = 0
    assert_rows = []
    nutr_buf = []

    rows = xlsx_reader.iter_rows(args.xlsx, 0)
    next(rows)  # cabecera
    for row in rows:
        ean_raw = ean_to_str(row[COL_EAN] if COL_EAN < len(row) else None)
        if not ean_raw:
            continue
        n += 1
        gn = gtin.normalize(ean_raw)
        gnorm = gn.normalized_value
        gscheme = gn.scheme
        cksum = (1 if gn.checksum_valid else 0) if gn.checksum_valid is not None else None

        name = cell(row, COL_NOMBRE) or cell(row, COL_DENOMINACION)
        brand = cell(row, COL_MARCA) or cell(row, COL_FABRICANTE)
        fabricante = cell(row, COL_FABRICANTE)
        ingredientes = cell(row, COL_INGREDIENTES)
        denominacion = cell(row, COL_DENOMINACION)
        submarca = cell(row, COL_SUBMARCA)
        porcion = cell(row, COL_PORCION)
        categoria = cell(row, COL_CATEGORIA)
        subcategoria = cell(row, COL_SUBCATEGORIA)
        ano = cell(row, COL_ANO)

        # EAN identico ya cargado: se omite (UNIQUE source_id+native_id+version).
        if cur.execute(
                "SELECT 1 FROM source_record WHERE source_id='AESAN' AND source_native_id=? "
                "AND source_version=?", (ean_raw, args.release)).fetchone():
            dup_skipped += 1
            continue

        # Buscar producto existente por GTIN-14 (EAN repetido dentro de AESAN).
        pid = None
        if gnorm:
            hit = cur.execute(
                "SELECT product_id FROM product_identifier WHERE normalized_value=? LIMIT 1",
                (gnorm,)).fetchone()
            if hit:
                pid = hit[0]
        if pid is None:
            cur.execute("""INSERT INTO canonical_product
                (product_type, canonical_name, name_lang, brand, category,
                 market_country, status, created_at, updated_at)
                VALUES ('food', ?, 'es', ?, ?, 'Spain', 'active', ?, ?)""",
                (name, brand, subcategoria or categoria, now, now))
            pid = cur.lastrowid
            created_new += 1
            win = 1
        else:
            matched_existing += 1
            win = 0  # el primer registro del producto sigue siendo el ganador

        # source_record de AESAN (procedencia + linaje). Un ganador por producto.
        raw_hash = common.sha256_text("|".join([
            ean_raw, name or "", brand or "", fabricante or "", ingredientes or "",
            categoria or "", subcategoria or "", ano or "",
        ]))
        cur.execute("""INSERT INTO source_record
            (source_id, source_native_id, retrieved_at, source_version,
             source_updated_at, raw_hash, product_id, is_winner)
            VALUES ('AESAN', ?, ?, ?, ?, ?, ?, ?)""",
            (ean_raw, args.retrieved, args.release, ano, raw_hash, pid, win))
        sr_id = cur.lastrowid

        # Identificador propio de AESAN.
        cur.execute("""INSERT INTO product_identifier
            (product_id, scheme, raw_value, normalized_value, checksum_valid,
             derived, country_scope, source_record_id)
            VALUES (?,?,?,?,?,0,'ES',?)""",
            (pid, gscheme or "UNKNOWN", ean_raw, gnorm, cksum, sr_id))

        # Afirmaciones en espanol.
        if name:
            assert_rows.append((pid, "name", "es", name, name, sr_id, win))
        if brand:
            assert_rows.append((pid, "brand", "es", brand, brand, sr_id, win))
        if fabricante:
            assert_rows.append((pid, "manufacturer", "es", fabricante, fabricante, sr_id, win))
        if denominacion:
            assert_rows.append((pid, "legal_name", "es", denominacion, denominacion, sr_id, win))
        if submarca:
            assert_rows.append((pid, "subbrand", "es", submarca, submarca, sr_id, win))
        if ingredientes:
            assert_rows.append((pid, "ingredients", "es", ingredientes, ingredientes, sr_id, win))
        if porcion:
            assert_rows.append((pid, "serving_size", "es", porcion, porcion, sr_id, win))
        if categoria:
            assert_rows.append((pid, "category", "es", categoria, categoria, sr_id, win))

        # Nutrientes (base per 100 g o 100 ml segun producto; Reglamento UE 1169/2011).
        for col_idx, (code, unit) in nutrients.AESAN_COLUMNS.items():
            amount = to_float(row[col_idx] if col_idx < len(row) else None)
            if amount is None:
                continue
            nutr_buf.append((pid, code, nutrients.label(code), amount, unit,
                             "per_100g_or_ml", sr_id))
            nutrient_rows += 1

        if len(assert_rows) >= BATCH:
            _flush_assertions(cur, assert_rows); assert_rows = []
        if len(nutr_buf) >= BATCH:
            _flush_nutrients(cur, nutr_buf); nutr_buf = []
        if args.limit and n >= args.limit:
            break

    _flush_assertions(cur, assert_rows)
    _flush_nutrients(cur, nutr_buf)
    conn.commit()
    print(f"AESAN: {n} filas; {matched_existing} unidas a productos existentes, "
          f"{created_new} nuevos; {dup_skipped} EAN identicos omitidos; "
          f"{nutrient_rows} nutrientes.")
    conn.execute("VACUUM;")
    conn.close()
    os.replace(args.db, final_db)
    print(f"OK. BD AESAN en {final_db}")


def _flush_assertions(cur, rows):
    if rows:
        cur.executemany("""INSERT INTO attribute_assertion
            (product_id, field_name, lang, normalized_value, raw_value,
             source_record_id, selected_as_canonical) VALUES (?,?,?,?,?,?,?)""", rows)


def _flush_nutrients(cur, rows):
    if rows:
        cur.executemany("""INSERT INTO product_nutrient
            (product_id, nutrient_code, nutrient_name, amount, unit, basis,
             source_record_id) VALUES (?,?,?,?,?,?,?)""", rows)


if __name__ == "__main__":
    main()
