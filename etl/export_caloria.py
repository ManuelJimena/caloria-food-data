r"""Exporta un SQLite PLANO (tabla `food`) desde una BD normalizada del proyecto.

Origen (--db), detectado por la tabla `source` (debe contener UNA sola fuente):
  * products.db (AESAN)   -> db/caloria_food_build.db (comparar con caloria_food.db,
                             el que se embebe en CalorIA, y sustituir a mano)
  * off_<iso>.db (OFF)    -> db/food_off_<iso>.db (USO INTERNO, ODbL: nunca en la app;
                             incluye tabla meta con licencia y atribucion)

Genera:
  * tabla `food` (contrato acordado con CalorIA): code GTIN-14, name, name_norm,
    brand, caloriesPer100g (int), protein/fat/carbs y micros (sugars, saturated,
    salt, fiber) por 100 g, source, last_updated.
  * indice sobre name_norm (plan B de busqueda con LIKE, sin depender de FTS5).
  * tabla virtual FTS5 `food_fts` (name+brand, unicode61 remove_diacritics, bm25).

Saneado (topes acordados con CalorIA): kcal en [0,900] (si no, NULL). Solo en OFF:
si falta la kcal pero hay kJ, kcal = kJ / 4,184 (mismo tope). En AESAN no se aplica
para no alterar caloria_food.db (afectaria a 7 productos; pendiente de decision).
Cada macro/micro en [0,100]
g/100 g (si no, NULL). El producto se mantiene aunque falte algun nutriente.
Hidratos OFF: carbsPer100g = hidratos disponibles (sin fibra) segun
nutrients.classify_off_carbs, segun la norma de etiquetado del pais del silo;
columna extra carbs_quality (verificado, norma, sin_confirmar) solo en los planos
OFF. Regla y conteos en la tabla meta.

last_updated: AESAN = fecha del conjunto (manifest); OFF = fecha de ultima
modificacion del producto en OFF (last_modified_t), o la release si falta.

Codigo: se normaliza a GTIN-14 (14 digitos, ceros a la izquierda). La app debe
normalizar el codigo escaneado con la MISMA regla (rellenar a 14) antes de la
igualdad exacta con food.code. Si dos registros dan el mismo code, gana el primero.

Aislamiento ODbL: un origen OFF solo escribe ficheros food_off_*.db, y el destino
nunca puede ser una BD normalizada (products.db, off_<iso>.db).

Uso:  python -I export_caloria.py [--db ..\db\products.db] [--out ruta] [--limit N]
      python -I export_caloria.py --db ..\db\off_fr.db        # -> db/food_off_fr.db
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import unicodedata
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gtin  # noqa: E402
import nutrients  # noqa: E402
import common  # noqa: E402
import text_case  # noqa: E402

SCHEMA = """
CREATE TABLE food (
    code             TEXT PRIMARY KEY,   -- GTIN-14 (14 digitos, ceros a la izquierda)
    code_raw         TEXT,               -- codigo tal cual en la fuente (informativo)
    name             TEXT NOT NULL,
    name_norm        TEXT NOT NULL,      -- minusculas sin acentos (plan B LIKE)
    brand            TEXT,
    caloriesPer100g  INTEGER,
    proteinPer100g   REAL,
    fatPer100g       REAL,
    carbsPer100g     REAL,
    sugarsPer100g    REAL,
    saturatedFatPer100g REAL,
    saltPer100g      REAL,
    fiberPer100g     REAL,
    source           TEXT,
    last_updated     TEXT
);
CREATE INDEX idx_food_name_norm ON food (name_norm);
"""

FTS = """
CREATE VIRTUAL TABLE food_fts USING fts5(
    name, brand, content='food', content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2'
);
"""


def strip_accents(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", s)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def norm_text(s: str) -> str:
    return strip_accents(s).lower().strip()


def to_gtin14(raw: str) -> str | None:
    cleaned = gtin.clean(raw)
    if cleaned.isdigit() and 6 <= len(cleaned) <= 14:
        return cleaned.rjust(14, "0")
    return None


def sane_kcal(v):
    return round(v) if (v is not None and 0 <= v <= 900) else None


def kcal_value(n, kj_fallback):
    kcal = n.get("energy_kcal")
    if kj_fallback and kcal is None and n.get("energy_kj") is not None:
        kcal = n["energy_kj"] / 4.184
    return sane_kcal(kcal)


def epoch_to_date(s):
    try:
        return datetime.fromtimestamp(int(s), tz=timezone.utc).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def aesan_dataset_date(src) -> str:
    """Fecha de ultima actualizacion de la release AESAN cargada en src (products.db),
    leida de data/raw/aesan/<release>/manifest.json. Sin manifest o sin fecha, aborta:
    nunca se pone una fecha por defecto (la app la muestra en la atribucion)."""
    row = src.execute("SELECT policy_version FROM source_policy_history WHERE source_id='AESAN' "
                      "ORDER BY rowid DESC LIMIT 1").fetchone()
    release = row[0] if row else None
    manifest = os.path.join(common.DATA_DIR, "raw", "aesan", str(release), "manifest.json")
    date = common.read_manifest_field(manifest, "last_updated") if release else None
    if not date:
        sys.exit(f"ABORTADO: no se puede leer last_updated de la release AESAN {release!r} ({manifest}).")
    return date


def sane_macro(v):
    return v if (v is not None and 0 <= v <= 100) else None


ALLOWED_SOURCES = ("AESAN", "OFF")
NEEDED_FIELDS = ("name", "legal_name", "brand")
NEEDED_NUTRIENTS = ("energy_kcal", "energy_kj", "protein", "fat", "carbohydrate_available",
                    "carbohydrate_off_unverified", "sugars", "saturated_fat", "salt", "fiber")
CARBS_RULE = ("carbsPer100g = hidratos disponibles (sin fibra), segun la norma de "
              "etiquetado del pais (carbs_regime). carbs_quality: verificado = fibra < 0,5 g "
              "(misma cifra con o sin fibra); norma = la ley fija el concepto: dato tal cual "
              "donde los hidratos excluyen la fibra (UE, EEE, Reino Unido, Suiza, Australia, "
              "Nueva Zelanda) o H - F donde el total la incluye (EE. UU., Canada); "
              "sin_confirmar = no se puede saber y se deja el dato tal cual. Nunca se suma "
              "la fibra. Regla: nutrients.classify_off_carbs.")


TEXT_CASE_RULE = ("name y brand: solo cambian las mayusculas (text_case.py). Textos en "
                  "MAYUSCULAS o minusculas -> nombre tipo frase y marca con inicial mayuscula; "
                  "textos con mezcla real de mayusculas y minusculas, tal cual. Unica letra que cambia: "
                  "la I turca con punto pasa a i. 'DO' en mayusculas solo en AESAN.")


def carbs_value(n, source_id, reasons, qualities, regime=None):
    """Devuelve (carbsPer100g, carbs_quality). AESAN: calidad None (no se exporta)."""
    if source_id == "AESAN":
        # AESAN: etiqueta UE oficial, hidratos disponibles por norma.
        return sane_macro(n.get("carbohydrate_available")), None
    val, quality, why = nutrients.classify_off_carbs(
        n.get("carbohydrate_off_unverified"), n.get("fiber"), regime)
    reasons[why] = reasons.get(why, 0) + 1
    val = sane_macro(val)
    if val is None:
        quality = None          # sin dato o fuera de tope: no hay calidad que indicar
    qualities[quality or "sin_dato"] = qualities.get(quality or "sin_dato", 0) + 1
    return val, quality


def default_out(db_path, source_id):
    if source_id == "AESAN":
        # Nunca sobrescribe caloria_food.db por defecto: se compara y se sustituye a mano.
        return os.path.join(common.DB_DIR, "caloria_food_build.db")
    base = os.path.splitext(os.path.basename(db_path))[0]          # off_fr
    return os.path.join(common.DB_DIR, f"food_{base}.db")          # food_off_fr.db


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=common.DEFAULT_DB)
    ap.add_argument("--out", default=None)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    if not os.path.exists(args.db):
        sys.exit(f"ABORTADO: no existe {args.db}")
    src = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    try:
        sources = [r[0] for r in src.execute("SELECT source_id FROM source")]
    except sqlite3.Error as e:
        sys.exit(f"ABORTADO: {args.db} no es una BD normalizada del proyecto ({e}).")
    if len(sources) != 1 or sources[0] not in ALLOWED_SOURCES:
        sys.exit(f"ABORTADO: {args.db} tiene fuentes {sources}; se espera una sola de {ALLOWED_SOURCES}.")
    source_id = sources[0]
    out_path = args.out or default_out(args.db, source_id)

    # Guards de aislamiento.
    if os.path.abspath(out_path) == os.path.abspath(args.db):
        sys.exit("ABORTADO: --out no puede ser la BD de origen.")
    if source_id == "OFF" and not os.path.basename(out_path).lower().startswith("food_off_"):
        sys.exit("ABORTADO: un export OFF (ODbL) solo puede escribir ficheros food_off_*.db "
                 "(nunca caloria_food*.db ni otros nombres).")
    if os.path.exists(out_path):
        try:
            chk = sqlite3.connect(f"file:{out_path}?mode=ro", uri=True)
            tables = {r[0] for r in chk.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            chk.close()
        except sqlite3.Error as e:
            sys.exit(f"ABORTADO: {out_path} existe y no es una BD SQLite legible ({e}); no se sobrescribe.")
        if "source" in tables:
            sys.exit(f"ABORTADO: {out_path} es una BD normalizada; no se sobrescribe.")
        if "meta" in tables:
            chk = sqlite3.connect(f"file:{out_path}?mode=ro", uri=True)
            kind = chk.execute("SELECT value FROM meta WHERE key='kind'").fetchone()
            chk.close()
            if kind:
                sys.exit(f"ABORTADO: {out_path} es un fichero '{kind[0]}' (juego de referencia); "
                         "no se sobrescribe.")

    if source_id == "AESAN":
        dataset_date = aesan_dataset_date(src)
    else:
        dataset_date = None
    print(f"Origen: {args.db} ({source_id}) -> {out_path}")

    # Registros de la fuente, en orden de carga.
    sr_rows = src.execute(
        "SELECT source_record_id, source_updated_at, source_version FROM source_record "
        "WHERE source_id=? ORDER BY source_record_id", (source_id,)).fetchall()

    # identificadores, afirmaciones y nutrientes -> dicts por source_record_id
    ident = dict(src.execute("SELECT source_record_id, raw_value FROM product_identifier"))
    assertions = {}
    q_f = ",".join("?" * len(NEEDED_FIELDS))
    for sr, field, raw in src.execute(
            f"SELECT source_record_id, field_name, raw_value FROM attribute_assertion "
            f"WHERE field_name IN ({q_f})", NEEDED_FIELDS):
        assertions.setdefault(sr, {})[field] = raw
    nutr = {}
    q_n = ",".join("?" * len(NEEDED_NUTRIENTS))
    for sr, code, amount in src.execute(
            f"SELECT source_record_id, nutrient_code, amount FROM product_nutrient "
            f"WHERE nutrient_code IN ({q_n})", NEEDED_NUTRIENTS):
        nutr.setdefault(sr, {})[code] = amount
    mk = src.execute("SELECT market_country FROM canonical_product LIMIT 1").fetchone()
    market = mk[0] if mk else None
    regime = nutrients.label_regime(market) if source_id == "OFF" else None
    src.close()

    if os.path.exists(out_path):
        os.remove(out_path)
    out = sqlite3.connect(out_path)
    out.executescript(SCHEMA)
    is_off = source_id == "OFF"
    if is_off:
        # Solo en los planos OFF: caloria_food.db conserva el contrato exacto de la app.
        out.execute("ALTER TABLE food ADD COLUMN carbs_quality TEXT")

    rows = []
    skipped = 0
    carb_reasons = {}
    carb_quality = {}
    for sr, upd, version in sr_rows:
        raw = ident.get(sr)
        a = assertions.get(sr, {})
        n = nutr.get(sr, {})
        name = a.get("name") or a.get("legal_name")
        brand = text_case.normalize_brand(a.get("brand"))
        name = text_case.normalize_name(
            name, a.get("brand"),
            text_case.ACRONYMS_ES if source_id == "AESAN" else frozenset())
        if not raw or not name:
            skipped += 1
            continue
        code = to_gtin14(raw)
        if not code:
            skipped += 1
            continue
        last_updated = dataset_date or epoch_to_date(upd) or version
        carbs, quality = carbs_value(n, source_id, carb_reasons, carb_quality, regime)
        row = (
            code, raw, name, norm_text(name), brand,
            kcal_value(n, kj_fallback=(source_id == "OFF")),
            sane_macro(n.get("protein")),
            sane_macro(n.get("fat")),
            carbs,
            sane_macro(n.get("sugars")),
            sane_macro(n.get("saturated_fat")),
            sane_macro(n.get("salt")),
            sane_macro(n.get("fiber")),
            source_id, last_updated,
        )
        rows.append(row + (quality,) if is_off else row)

    # Orden estable por codigo de origen (texto): reproduce el orden de filas (rowid)
    # de caloria_food.db y asi el orden de los empates en las busquedas.
    rows.sort(key=lambda r: r[1])
    if args.limit:
        rows = rows[:args.limit]

    cols = ("code, code_raw, name, name_norm, brand, caloriesPer100g, proteinPer100g, "
            "fatPer100g, carbsPer100g, sugarsPer100g, saturatedFatPer100g, saltPer100g, "
            "fiberPer100g, source, last_updated" + (", carbs_quality" if is_off else ""))
    marks = ",".join("?" * (16 if is_off else 15))
    out.executemany(f"INSERT OR IGNORE INTO food ({cols}) VALUES ({marks})", rows)
    out.commit()

    # FTS5 (si el SQLite lo soporta); si no, la app usa name_norm + LIKE.
    fts_ok = True
    try:
        out.executescript(FTS)
        out.execute("INSERT INTO food_fts(rowid, name, brand) "
                    "SELECT rowid, name, IFNULL(brand,'') FROM food")
        out.commit()
    except sqlite3.OperationalError as e:
        fts_ok = False
        print(f"  AVISO: FTS5 no disponible en este SQLite ({e}); se entrega solo name_norm.")

    # Metadatos de licencia solo en los planos OFF (ODbL). caloria_food.db no cambia.
    if source_id == "OFF":
        s = common.SOURCES["OFF"]
        out.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        out.executemany("INSERT INTO meta VALUES (?,?)", [
            ("source", "OFF"), ("license", s["license_id"]),
            ("attribution", s["attribution_text"]),
            ("derived_from", os.path.basename(args.db)),
            ("generated_at", common.now_iso()),
            ("usage", "Uso interno. Base derivada ODbL: si se publica, debe ofrecerse bajo ODbL."),
            ("market_country", market or ""),
            ("carbs_rule", CARBS_RULE),
            ("carbs_regime", regime),
            ("carbs_reasons", json.dumps(carb_reasons, sort_keys=True)),
            ("carbs_quality", json.dumps(carb_quality, sort_keys=True)),
            ("text_case", TEXT_CASE_RULE),
        ])
        out.commit()

    out.execute("VACUUM")
    out.commit()
    n_food = out.execute("SELECT COUNT(*) FROM food").fetchone()[0]
    size = os.path.getsize(out_path)
    out.close()
    print(f"OK: {out_path}")
    print(f"  productos: {n_food} (saltados sin code/name: {skipped}; "
          f"codigo repetido: {len(rows) - n_food})")
    if carb_reasons:
        print(f"  hidratos (regla OFF): {json.dumps(carb_reasons, sort_keys=True)}")
        print(f"  calidad hidratos ({regime}): {json.dumps(carb_quality, sort_keys=True)}")
    print(f"  FTS5: {'si' if fts_ok else 'NO (usar name_norm+LIKE)'}")
    print(f"  tamano: {size/1024/1024:.1f} MB")


if __name__ == "__main__":
    main()
