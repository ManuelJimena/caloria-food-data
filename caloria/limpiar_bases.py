# -*- coding: utf-8 -*-
"""Limpieza de las bases de alimentos por país (D-0009, Fase 2). Opciones A + B aprobadas el 02/12/2026.

Lee las BD de --entrada SIN modificarlas y escribe copias limpias en --salida (por defecto BBDD/CalorIA,
la carpeta que empaqueta Gradle). La entrada es la salida de 'componer_bases.py' (ETL -> composición ->
limpieza). BBDD/CalorIA_original guarda las bases tal como llegaron (copia de seguridad, fuera de Git).

* A. Repara sin fuentes externas:
  - kcal ausentes con proteína, carbohidratos y grasa -> kcal = Atwater (4·P + 4·C + 9·G).
  - kcal que en realidad son kJ (aprox. 4,184 x Atwater) -> kcal / 4,184; el valor original queda en
    la columna 'calories_original'.
* B. Marca cada fila en la columna nueva 'quality'; no borra ninguna (no se pierde ningún código):
  'ok' · 'corregido' (reparada por A) · 'dudoso' (datos incoherentes) · 'sin_datos' (sin kcal).
* Corrige meta.market_country (las tildes llegaron como «?») y añade meta.clean_version y clean_date.
* Escribe informe.md e informe.csv con los recuentos por país.
* v3 (02/12/2026, respuesta de Open Food Facts: su base no puede ir agrupada con otras): España se separa en
  'caloria_food_es.db' (solo OFF, ODbL) y 'caloria_nat_es.db' (solo AESAN, aviso legal de AESAN). Las bases
  nacionales ('caloria_nat_<cc>.db') llevan en 'meta' su propia fuente, licencia y atribución, sin ODbL.
* v2 (02/12/2026, opción A de D-0009, cumplir la ODbL): restaura la procedencia real. Columna 'source'
  por fila ('AESAN' u 'OFF'; en España, AESAN si el código está en caloria_food.db de la ETL, que tuvo
  prioridad en la unión) y en 'meta': source, license (ODbL-1.0), license_url, attribution (OFF),
  derived_from (versión del volcado de OFF), method_url (método público) y, en España, attribution_aesan
  (con tildes y el aviso de datos procesados). Las versiones salen de los
  manifest.json de la ETL que generó las bases (su carpeta data/raw/).

Uso (desde la raíz del repo; solo biblioteca estándar):
    python -I tools/bases/limpiar_bases.py --off-manifest <BBDD>/data/raw/off/<fecha>/manifest.json
        --aesan-manifest <BBDD>/data/raw/aesan/2022/manifest.json
        --entrada <salida de componer_bases.py> [--salida BBDD/CalorIA] [--paises es,ar] [--forzar]
(--forzar rehace las BD que ya existan en la salida.)
"""
import argparse
import csv
import datetime
import json
import os
import re
import shutil
import sqlite3
import sys

CLEAN_VERSION = "3"

OFF_ATTRIBUTION = "Contains data from Open Food Facts, available under the Open Database License (ODbL)."
ODBL_URL = "https://opendatacommons.org/licenses/odbl/1-0/"
# Método público de obtención de las bases (oferta de la cláusula 4.6 de la ODbL) y copia descargable.
METHOD_URL = "https://github.com/ManuelJimena/caloria-food-data"
# El manifest de AESAN de la ETL escribe sin tildes; la cita se muestra con la ortografía correcta.
AESAN_FIXES = (("Espana", "España"), ("Ultima actualizacion", "Última actualización"))
AESAN_PROCESSED = " Datos procesados por CalorIA (mayúsculas, kcal calculadas o convertidas de kJ): ver el método."
AESAN_LEGAL_URL = "https://www.aesan.gob.es/aviso-legal"

# Nombre del país (en español) por código ISO; corrige los «?» de market_country.
COUNTRY_NAMES = {
    "ar": "Argentina", "at": "Austria", "au": "Australia", "be": "Bélgica", "bg": "Bulgaria",
    "br": "Brasil", "ca": "Canadá", "ch": "Suiza", "cz": "Chequia", "de": "Alemania",
    "dk": "Dinamarca", "es": "España", "fi": "Finlandia", "fr": "Francia", "gb": "Reino Unido",
    "gr": "Grecia", "hu": "Hungría", "ie": "Irlanda", "in": "India", "it": "Italia",
    "jp": "Japón", "lt": "Lituania", "lu": "Luxemburgo", "ma": "Marruecos", "mx": "México",
    "nl": "Países Bajos", "no": "Noruega", "nz": "Nueva Zelanda", "pl": "Polonia", "pt": "Portugal",
    "ro": "Rumanía", "ru": "Rusia", "sa": "Arabia Saudí", "se": "Suecia", "sg": "Singapur",
    "th": "Tailandia", "tr": "Turquía", "us": "Estados Unidos", "za": "Sudáfrica",
}

DB_PATTERN = re.compile(r"^caloria_(food|nat)_([a-z]{2})\.db$")

# Atwater con los tres macros (solo se usa cuando los tres existen).
ATWATER = "(4 * proteinPer100g + 4 * carbsPer100g + 9 * fatPer100g)"
HAS_MACROS = "(proteinPer100g IS NOT NULL AND carbsPer100g IS NOT NULL AND fatPer100g IS NOT NULL)"
MACRO_SUM = "(coalesce(proteinPer100g, 0) + coalesce(carbsPer100g, 0) + coalesce(fatPer100g, 0))"
# Mismo criterio que LocalFoodRepository (margen amplio: más de 50 kcal Y más del 35 %).
INCOHERENT = (
    f"({HAS_MACROS} AND abs(caloriesPer100g - {ATWATER}) > 50 "
    f"AND abs(caloriesPer100g - {ATWATER}) > 0.35 * max(caloriesPer100g, {ATWATER}, 1))"
)
# kJ guardados como kcal: el valor está a +-15 % de 4,184 x Atwater.
LOOKS_LIKE_KJ = f"({ATWATER} >= 10 AND abs(caloriesPer100g - 4.184 * {ATWATER}) <= 0.15 * 4.184 * {ATWATER})"
# Valores imposibles o contradictorios (la fila se conserva, marcada como dudosa).
IMPLAUSIBLE = (
    f"({INCOHERENT}"
    " OR caloriesPer100g < 0 OR caloriesPer100g > 900"
    " OR proteinPer100g < 0 OR proteinPer100g > 100"
    " OR carbsPer100g < 0 OR carbsPer100g > 100"
    " OR fatPer100g < 0 OR fatPer100g > 100"
    f" OR {MACRO_SUM} > 105"
    " OR sugarsPer100g > carbsPer100g + 0.5"
    " OR saturatedFatPer100g > fatPer100g + 0.5"
    " OR (caloriesPer100g = 0 AND proteinPer100g IS NULL AND carbsPer100g IS NULL AND fatPer100g IS NULL))"
)

QUALITIES = ("ok", "corregido", "dudoso", "sin_datos")


def clean_db(path, cc, today, prov, national=False):
    """Limpia la BD de 'path' (ya copiada) y devuelve un dict con los recuentos. [national]: base nacional
    aparte (AESAN en España), sin datos ni licencia de Open Food Facts."""
    con = sqlite3.connect(path, isolation_level=None)
    try:
        cols = {row[1] for row in con.execute("PRAGMA table_info(food)")}
        if "quality" in cols:
            raise RuntimeError("la BD de entrada ya tiene la columna quality (¿ya estaba limpia?)")
        stats = {"pais": cc + (" (nacional)" if national else ""), "filas": con.execute("SELECT count(*) FROM food").fetchone()[0]}

        con.execute("BEGIN")
        con.execute("ALTER TABLE food ADD COLUMN quality TEXT NOT NULL DEFAULT 'ok'")
        con.execute("ALTER TABLE food ADD COLUMN calories_original INTEGER")

        # A1: sin kcal pero con los tres macros plausibles -> kcal por Atwater.
        cur = con.execute(
            f"UPDATE food SET caloriesPer100g = CAST(round({ATWATER}) AS INTEGER), quality = 'corregido' "
            f"WHERE caloriesPer100g IS NULL AND {HAS_MACROS} AND {ATWATER} BETWEEN 1 AND 900 AND {MACRO_SUM} <= 100"
        )
        stats["kcal_calculadas"] = cur.rowcount

        # A2: kJ guardados como kcal -> se convierten; el valor original se conserva.
        cur = con.execute(
            "UPDATE food SET calories_original = caloriesPer100g, "
            "caloriesPer100g = CAST(round(caloriesPer100g / 4.184) AS INTEGER), quality = 'corregido' "
            f"WHERE caloriesPer100g IS NOT NULL AND {INCOHERENT} AND {LOOKS_LIKE_KJ} "
            "AND caloriesPer100g / 4.184 <= 900"
        )
        stats["kj_convertidos"] = cur.rowcount

        # B: sin kcal -> sin_datos; datos imposibles -> dudoso (también si una corrección no basta).
        con.execute("UPDATE food SET quality = 'sin_datos' WHERE caloriesPer100g IS NULL")
        con.execute(f"UPDATE food SET quality = 'dudoso' WHERE caloriesPer100g IS NOT NULL AND {IMPLAUSIBLE}")

        # meta: país con tildes correctas (solo si el valor actual encaja con «?» como comodín).
        row = con.execute("SELECT value FROM meta WHERE key = 'market_country'").fetchone()
        name = COUNTRY_NAMES.get(cc)
        stats["market_country_antes"] = row[0] if row else ""
        if name is None:
            stats["aviso"] = f"país {cc} sin nombre en COUNTRY_NAMES; market_country sin cambios"
        elif row is None or re.fullmatch(re.escape(row[0]).replace(r"\?", "."), name):
            con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('market_country', ?)", (name,))
        else:
            stats["aviso"] = f"market_country «{row[0]}» no encaja con «{name}»; sin cambios"
        # Procedencia y licencia reales: cada fichero tiene UNA sola fuente (v3).
        if national:
            con.execute("UPDATE food SET source = 'AESAN'")
            meta_v2 = {
                "source": "AESAN",
                "license": "AESAN-aviso-legal",
                "license_url": AESAN_LEGAL_URL,
                "attribution": prov["aesan_attribution"],
                "method_url": METHOD_URL,
            }
        else:
            con.execute("UPDATE food SET source = 'OFF'")
            meta_v2 = {
                "source": "Open Food Facts",
                "license": "ODbL-1.0",
                "license_url": ODBL_URL,
                "attribution": OFF_ATTRIBUTION,
                "derived_from": "Open Food Facts, volcado %s (%s)" % (prov["off_release"], prov["off_url"]),
                "method_url": METHOD_URL,
            }
        # Claves de la versión 2 que ya no corresponden (la unión de España).
        con.execute("DELETE FROM meta WHERE key IN ('attribution_aesan', 'meta_note', 'usage')")
        for k, v in meta_v2.items():
            con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (k, v))
        con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('clean_version', ?)", (CLEAN_VERSION,))
        con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('clean_date', ?)", (today,))
        con.execute("COMMIT")

        for q in QUALITIES:
            stats[q] = con.execute("SELECT count(*) FROM food WHERE quality = ?", (q,)).fetchone()[0]
        stats["market_country"] = con.execute(
            "SELECT value FROM meta WHERE key = 'market_country'").fetchone()[0]
        total = sum(stats[q] for q in QUALITIES)
        if total != stats["filas"]:
            raise RuntimeError(f"recuento por calidad ({total}) distinto del total ({stats['filas']})")
        check = con.execute("PRAGMA quick_check").fetchone()[0]
        if check != "ok":
            raise RuntimeError(f"quick_check: {check}")
        con.execute("VACUUM")
        return stats
    except Exception:
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise
    finally:
        con.close()


def write_reports(out_dir, rows, today):
    fields = ["pais", "market_country", "filas", "ok", "corregido", "dudoso", "sin_datos",
              "kcal_calculadas", "kj_convertidos", "aviso"]
    with open(os.path.join(out_dir, "informe.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, delimiter=";", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tot = {k: sum(r[k] for r in rows) for k in fields[2:9]}
    with open(os.path.join(out_dir, "informe.md"), "w", encoding="utf-8") as f:
        f.write(f"# Informe de limpieza de bases (clean_version {CLEAN_VERSION}, {today})\n\n")
        f.write("| País | Filas | ok | corregido | dudoso | sin_datos | kcal calculadas | kJ convertidos |\n")
        f.write("|---|---:|---:|---:|---:|---:|---:|---:|\n")
        for r in rows:
            f.write(f"| {r['pais']} ({r['market_country']}) | {r['filas']} | {r['ok']} | {r['corregido']} | "
                    f"{r['dudoso']} | {r['sin_datos']} | {r['kcal_calculadas']} | {r['kj_convertidos']} |\n")
        f.write(f"| **Total** | {tot['filas']} | {tot['ok']} | {tot['corregido']} | {tot['dudoso']} | "
                f"{tot['sin_datos']} | {tot['kcal_calculadas']} | {tot['kj_convertidos']} |\n")
        avisos = [r for r in rows if r.get("aviso")]
        if avisos:
            f.write("\n## Avisos\n\n" + "".join(f"- {r['pais']}: {r['aviso']}\n" for r in avisos))


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--entrada", required=True,
                    help="salida de componer_bases.py (BBDD/CalorIA_original son las bases tal como llegaron)")
    ap.add_argument("--salida", default="BBDD/CalorIA")
    ap.add_argument("--off-manifest", required=True, help="manifest.json del volcado de OFF (ETL de BBDD)")
    ap.add_argument("--aesan-manifest", help="manifest.json de AESAN (ETL de BBDD); obligatorio si se procesa es")
    ap.add_argument("--paises", help="lista separada por comas (por defecto, todos)")
    ap.add_argument("--forzar", action="store_true", help="sobrescribe las BD que ya existan en --salida")
    args = ap.parse_args(argv)

    src_dir, out_dir = os.path.abspath(args.entrada), os.path.abspath(args.salida)
    if src_dir == out_dir:
        sys.exit("--salida debe ser distinta de --entrada (los originales no se tocan)")
    wanted = {p.strip().lower() for p in args.paises.split(",")} if args.paises else None
    dbs = sorted((m.group(2), m.group(1) == "nat", name) for name in os.listdir(src_dir) if (m := DB_PATTERN.match(name)))
    dbs = [(cc, nat, name) for cc, nat, name in dbs if wanted is None or cc in wanted]
    if not dbs:
        sys.exit("no hay BD que procesar")
    os.makedirs(out_dir, exist_ok=True)
    today = datetime.date.today().isoformat()
    with open(args.off_manifest, encoding="utf-8") as f:
        off_m = json.load(f)
    prov = {"off_release": off_m["release"], "off_url": off_m.get("url", "")}
    if any(nat for _, nat, _ in dbs):
        if not args.aesan_manifest:
            sys.exit("La base nacional de España necesita --aesan-manifest (procedencia AESAN)")
        with open(args.aesan_manifest, encoding="utf-8") as f:
            text = json.load(f)["attribution_text"]
        for wrong, right in AESAN_FIXES:
            text = text.replace(wrong, right)
        prov["aesan_attribution"] = text + AESAN_PROCESSED

    rows, failed = [], []
    for cc, nat, name in dbs:
        target = os.path.join(out_dir, name)
        if os.path.exists(target) and not args.forzar:
            print(f"{cc}: ya existe {target}; usa --forzar para rehacerla", flush=True)
            failed.append(cc)
            continue
        tmp = target + ".tmp"
        try:
            shutil.copyfile(os.path.join(src_dir, name), tmp)
            stats = clean_db(tmp, cc, today, prov, national=nat)
            os.replace(tmp, target)
            rows.append(stats)
            print(f"{cc}: {stats['filas']} filas · ok {stats['ok']} · corregido {stats['corregido']} · "
                  f"dudoso {stats['dudoso']} · sin_datos {stats['sin_datos']}", flush=True)
        except Exception as e:  # una BD que falla no bloquea las demás
            if os.path.exists(tmp):
                os.remove(tmp)
            print(f"{cc}: ERROR {e}", flush=True)
            failed.append(cc)
    if rows:
        write_reports(out_dir, rows, today)
    if failed:
        sys.exit(f"fallaron: {', '.join(failed)}")


if __name__ == "__main__":
    main()
