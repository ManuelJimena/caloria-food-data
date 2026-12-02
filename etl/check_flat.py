r"""Comprueba que un plano (tabla food) es correcto respecto a su BD de origen.

Uso:  python -I check_flat.py --flat <plano.db> --src <origen.db> [--json salida.json]
      plano AESAN: --flat caloria_food.db --src products.db
      plano OFF:   --flat food_off_es.db  --src off_es.db

Reproduce de forma independiente lo que debe producir export_caloria.py y lo compara
fila a fila (cada comprobacion cuenta fallos; RESULTADO: OK solo si todas dan 0):
  * filas: el plano tiene exactamente los productos que el origen debe producir
    (con codigo valido y nombre; un producto por GTIN-14). Detecta filas que faltan o
    sobran;
  * codigo: code = GTIN-14 de code_raw, y code_raw es el del registro ganador;
  * textos: name y brand solo cambian el caso (unica letra que cambia: I turca con
    punto -> i), siguen text_case y son idempotentes; name_norm = norm_text(origen);
  * nutrientes: kcal, proteinas, grasas, hidratos (regla del pais), azucares,
    saturadas, sal y fibra = valor del origen con el mismo saneado; carbs_quality;
  * source y last_updated;
  * estructura: integridad SQLite, FTS5 completo; en OFF, meta completa (licencia
    ODbL, pais, regimen de hidratos, text_case) y un solo pais en el silo.
Solo lee (connect_ro). Codigo de salida 0 = OK, 1 = fallos.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
import nutrients  # noqa: E402
import text_case  # noqa: E402
from export_caloria import (NEEDED_NUTRIENTS, aesan_dataset_date, epoch_to_date,  # noqa: E402
                            kcal_value, norm_text, sane_macro, to_gtin14)

META_OFF = ("source", "license", "attribution", "derived_from", "market_country",
            "carbs_rule", "carbs_regime", "carbs_reasons", "carbs_quality", "text_case")
MACROS = (("proteinPer100g", "protein"), ("fatPer100g", "fat"), ("sugarsPer100g", "sugars"),
          ("saturatedFatPer100g", "saturated_fat"), ("saltPer100g", "salt"),
          ("fiberPer100g", "fiber"))
NIDX = {c: i for i, c in enumerate(NEEDED_NUTRIENTS)}


def only_case(orig, new):
    if orig is None or new is None:
        return orig == new
    if len(orig) != len(new):
        return False
    return all(a == b or a.casefold() == b.casefold() or (a == "İ" and b == "i")
               for a, b in zip(orig, new))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--flat", required=True)
    ap.add_argument("--src", required=True)
    ap.add_argument("--json", default=None)
    ap.add_argument("--examples", type=int, default=3)
    args = ap.parse_args()

    src = common.connect_ro(args.src)
    flat = common.connect_ro(args.flat)
    sources = [r[0] for r in src.execute("SELECT DISTINCT source_id FROM source")]
    if sources not in (["AESAN"], ["OFF"]):
        sys.exit(f"ABORTADO: {args.src} tiene fuentes {sources}; se espera solo AESAN o solo OFF.")
    source_id = sources[0]
    is_off = source_id == "OFF"
    fails, ex = {}, {}

    def fail(key, sample=None):
        fails[key] = fails.get(key, 0) + 1
        if sample is not None and len(ex.setdefault(key, [])) < args.examples:
            ex[key].append(sample)

    # --- Estructura
    if flat.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        fail("integridad")
    n_food = flat.execute("SELECT COUNT(*) FROM food").fetchone()[0]
    if n_food == 0:
        fail("plano_vacio")
    try:
        n_idx = flat.execute("SELECT COUNT(*) FROM food_fts_docsize").fetchone()[0]
        if n_idx != n_food:
            fail("fts5_incompleto", (n_idx, n_food))
    except Exception as e:  # noqa: BLE001
        fail("fts5_ausente", str(e))
    cols = [r[1] for r in flat.execute("PRAGMA table_info(food)")]
    if ("carbs_quality" in cols) != is_off:
        fail("columna_carbs_quality")

    regime = None
    dataset_date = None
    if is_off:
        markets = [r[0] for r in src.execute("SELECT DISTINCT market_country FROM canonical_product")]
        if len(markets) != 1:
            fail("silo_con_varios_paises", markets)
        meta = dict(flat.execute("SELECT key, value FROM meta"))
        for k in META_OFF:
            if not meta.get(k):
                fail("meta_incompleta", k)
        if meta.get("license") != "ODbL-1.0":
            fail("meta_licencia", meta.get("license"))
        if markets and meta.get("market_country") != markets[0]:
            fail("meta_pais", (meta.get("market_country"), markets[0]))
        regime = nutrients.label_regime(markets[0] if markets else "")
        if meta.get("carbs_regime") != regime:
            fail("meta_regimen", (meta.get("carbs_regime"), regime))
    else:
        dataset_date = aesan_dataset_date(src)

    # --- Lo que el origen debe producir (misma logica que export_caloria, escrita aparte)
    ident = dict(src.execute("SELECT source_record_id, raw_value FROM product_identifier"))
    attrs = {}
    for sr, f, v in src.execute("SELECT source_record_id, field_name, raw_value FROM attribute_assertion "
                                "WHERE field_name IN ('name','legal_name','brand')"):
        attrs.setdefault(sr, {})[f] = v
    nut = {}
    q_n = ",".join("?" * len(NEEDED_NUTRIENTS))
    for sr, c, a in src.execute(f"SELECT source_record_id, nutrient_code, amount FROM product_nutrient "
                                f"WHERE nutrient_code IN ({q_n})", NEEDED_NUTRIENTS):
        t = nut.get(sr)
        if t is None:
            t = nut[sr] = [None] * len(NEEDED_NUTRIENTS)
        t[NIDX[c]] = a
    cand = []
    for sr, upd, version in src.execute("SELECT source_record_id, source_updated_at, source_version "
                                        "FROM source_record WHERE source_id=? ORDER BY source_record_id",
                                        (source_id,)):
        raw = ident.get(sr)
        a = attrs.get(sr, {})
        name = a.get("name") or a.get("legal_name")
        if not raw or not name:
            continue
        code = to_gtin14(raw)
        if not code:
            continue
        cand.append((raw, code, sr, upd, version))
    cand.sort(key=lambda r: r[0])                     # mismo orden que el plano
    expected = {}
    for raw, code, sr, upd, version in cand:
        expected.setdefault(code, (raw, sr, upd, version))   # INSERT OR IGNORE: gana el primero
    del cand

    extra = text_case.ACRONYMS_ES if source_id == "AESAN" else frozenset()
    sel = ("code, code_raw, name, name_norm, brand, caloriesPer100g, carbsPer100g, "
           + ", ".join(c for c, _ in MACROS) + ", source, last_updated"
           + (", carbs_quality" if is_off else ""))
    seen = set()
    for row in flat.execute(f"SELECT {sel} FROM food"):
        code, code_raw, name, name_norm, brand, kcal, carbs = row[:7]
        macros = row[7:7 + len(MACROS)]
        source, last_updated = row[7 + len(MACROS):9 + len(MACROS)]
        quality = row[-1] if is_off else None
        seen.add(code)
        if code != to_gtin14(code_raw or ""):
            fail("code_no_es_gtin14_de_code_raw", (code, code_raw))
        e = expected.get(code)
        if e is None:
            fail("fila_que_sobra", (code, code_raw))
            continue
        raw, sr, upd, version = e
        if code_raw != raw:
            fail("code_raw_no_es_el_ganador", (code, code_raw, raw))
        a = attrs.get(sr, {})
        oname, obrand = a.get("name") or a.get("legal_name"), a.get("brand")
        t = nut.get(sr) or [None] * len(NEEDED_NUTRIENTS)
        n = {c: t[i] for c, i in NIDX.items() if t[i] is not None}
        # textos
        if not (only_case(oname, name) and only_case(obrand, brand)):
            fail("texto_no_solo_caso", (oname, name))
        if name != text_case.normalize_name(oname, obrand, extra) or brand != text_case.normalize_brand(obrand):
            fail("texto_no_sigue_regla", (oname, name))
        if name != text_case.normalize_name(name, brand, extra) or brand != text_case.normalize_brand(brand):
            fail("texto_no_idempotente", name)
        if name_norm != norm_text(oname):
            fail("name_norm_distinto", (oname, name_norm))
        # nutrientes
        if kcal != kcal_value(n, kj_fallback=is_off):
            fail("kcal_distinta", (code, kcal, kcal_value(n, kj_fallback=is_off)))
        for (col, ncode), got in zip(MACROS, macros):
            if got != sane_macro(n.get(ncode)):
                fail(f"{col}_distinto", (code, got, sane_macro(n.get(ncode))))
        if is_off:
            val, qual, _ = nutrients.classify_off_carbs(
                n.get("carbohydrate_off_unverified"), n.get("fiber"), regime)
            val = sane_macro(val)
            if val is None:
                qual = None
        else:
            val, qual = sane_macro(n.get("carbohydrate_available")), None
        if carbs != val or quality != qual:
            fail("hidratos_no_siguen_regla", (code, carbs, val, quality, qual))
        # procedencia
        if source != source_id:
            fail("source_distinto", (code, source))
        want_date = dataset_date or epoch_to_date(upd) or version
        if last_updated != want_date:
            fail("last_updated_distinto", (code, last_updated, want_date))
    missing = set(expected) - seen
    if missing:
        fails["filas_que_faltan"] = len(missing)
        ex["filas_que_faltan"] = sorted(missing)[:args.examples]

    report = {"plano": os.path.basename(args.flat), "origen": os.path.basename(args.src),
              "fuente": source_id, "filas": n_food, "filas_esperadas": len(expected),
              "regimen": regime, "fallos": fails, "ejemplos": ex, "ok": not fails}
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=1)
    print(f"{report['plano']} ({source_id}, {n_food} filas de {len(expected)} esperadas): "
          + ("sin fallos" if not fails else json.dumps(fails, ensure_ascii=False)))
    print("RESULTADO:", "OK" if not fails else "NO OK")
    sys.exit(0 if not fails else 1)


if __name__ == "__main__":
    main()
