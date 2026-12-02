r"""Regenera TODAS las bases del proyecto de forma repetible y comprobada.

Hace, en este orden, dentro de una carpeta de preparacion (por defecto db/_rebuild):
  0. Comprueba las descargas (existen y su SHA-256 coincide con su manifest.json).
  1. Tests unitarios: gtin, regla de hidratos y normalizacion de textos.
  2. AESAN: load_aesan + verify_db -> products.db; export -> caloria_food.db (app).
  3. OFF separado por pais: build_off.py --country <pais> -> off_<iso>.db + verify_db.
  4. Planos OFF: export_caloria.py -> food_off_<iso>.db (hidratos por norma del pais,
     textos normalizados, FTS5, meta ODbL).
  5. Comprobacion de cada plano contra su origen (check_flat.py: filas, codigos,
     textos, todos los nutrientes, procedencia, FTS5, meta).
  6. Juego de referencia: build_reference_es.py -> food_off_ref_es.db + test_reference.py.
  7. Comparacion con lo actual (compare_flat.py): caloria_food.db completo; planos OFF
     por codigos (filas y codigos que desaparecen).
  8. Solo con --apply y si TODO dio OK: sustituye los ficheros de db/ de forma
     atomica: comprueba antes que ninguno esta en uso, mueve los actuales a
     db/_prev/<fecha>/ y coloca los nuevos; si algo falla, lo revierte todo.
     Si caloria_food.db cambia de contenido exige --accept-app-changes; si algun plano
     OFF pierde codigos exige --accept-off-changes.

Uso habitual:
  python -I rebuild.py --skip-aesan --skip-silos                 # cambio de regla (~2 min)
  python -I rebuild.py --skip-aesan --off-release 2027-03-01     # volcado nuevo de OFF
  python -I rebuild.py ... --apply [--accept-app-changes] [--accept-off-changes]

El informe queda en <stage>/REPORT.json. Nunca escribe en db/ sin --apply.
"""
from __future__ import annotations

import argparse
import contextlib
import glob
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

ETL = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ETL)
import common  # noqa: E402
from build_off import COUNTRY_ISO  # noqa: E402

UNIT_TESTS = ("test_gtin.py", "test_carbs.py", "test_text_case.py")
AESAN_XLSX = os.path.join(common.DATA_DIR, "raw", "aesan", "2022", "BasedatosWeb.xlsx")
OFF_FILE = "en.openfoodfacts.org.products.csv.gz"
LOCK = os.path.join(common.DB_DIR, "_rebuild.lock")


class Fallo(Exception):
    pass


def run(args, label, env=None, ok_codes=(0,)):
    """Ejecuta un script de etl/ con python -I; devuelve (codigo, salida)."""
    cmd = [sys.executable, "-I", *map(str, args)]
    t0 = time.time()
    p = subprocess.run(cmd, cwd=ETL, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env={**os.environ, **(env or {})})
    out = (p.stdout or "") + (p.stderr or "")
    print(f"  [{'OK' if p.returncode in ok_codes else 'FALLO'}] {label} ({time.time() - t0:.0f} s)")
    if p.returncode not in ok_codes:
        print("    " + "\n    ".join(out.strip().splitlines()[-15:]))
        raise Fallo(f"{label}: codigo {p.returncode}")
    return p.returncode, out


def parallel(jobs, tasks):
    """tasks: lista de tuplas de argumentos de run(). Falla si alguna falla."""
    errors = []

    def one(t):
        try:
            return run(*t)
        except Fallo as e:
            errors.append(str(e))
            return None
    with ThreadPoolExecutor(max_workers=jobs) as ex:
        results = list(ex.map(one, tasks))
    if errors:
        raise Fallo("; ".join(errors))
    return results


def check_manifest(path):
    man = os.path.join(os.path.dirname(path), "manifest.json")
    if not os.path.isfile(path):
        raise Fallo(f"no existe la descarga {path}")
    if not os.path.isfile(man):
        raise Fallo(f"falta {man} (con sha256): crea el manifest antes de usar la descarga")
    want = (common.read_manifest_field(man, "sha256") or "").lower()
    got = common.sha256_file(path).lower()
    if want != got:
        raise Fallo(f"SHA-256 de {path} no coincide con su manifest ({got} != {want})")
    print(f"  [OK] {os.path.relpath(path, common.PROJECT_DIR)}: SHA-256 coincide con manifest.json")


def latest_off_release():
    rels = sorted(os.path.basename(os.path.dirname(p)) for p in
                  glob.glob(os.path.join(common.DATA_DIR, "raw", "off", "*", OFF_FILE)))
    if not rels:
        raise Fallo("no hay ningun volcado de OFF en data/raw/off/<fecha>/ (usa fetch_off.py)")
    return rels[-1]


def silo_release(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        row = con.execute("SELECT policy_version FROM source_policy_history "
                          "ORDER BY rowid DESC LIMIT 1").fetchone()
        return row[0] if row else None
    finally:
        con.close()


def apply_atomic(stage, db, built, stamp):
    """Sustituye db/<name> por stage/<name> para todo built, o nada.
    Devuelve la carpeta con las versiones anteriores."""
    pairs = [(os.path.join(stage, n), os.path.join(db, n)) for n in built]
    # 1) Ningun destino en uso (en Windows no se puede renombrar un fichero abierto).
    for _, dst in pairs:
        if os.path.exists(dst):
            probe = dst + ".enuso"
            try:
                os.rename(dst, probe)
            except OSError as e:
                raise Fallo(f"{dst} esta en uso o bloqueado ({e}); cierralo y repite. No se ha sustituido nada.")
            try:
                os.rename(probe, dst)
            except OSError as e:
                raise Fallo(f"NO SE PUDO devolver {probe} a {dst} ({e}): renombralo a mano.")
    prev = os.path.join(db, "_prev", stamp)
    os.makedirs(prev)
    moved, placed = [], []
    try:
        for src, dst in pairs:
            if os.path.exists(dst):
                bk = os.path.join(prev, os.path.basename(dst))
                os.replace(dst, bk)
                moved.append((dst, bk))
            os.replace(src, dst)
            placed.append((src, dst))
    except OSError as e:
        errs = []
        for src, dst in reversed(placed):
            try:
                os.replace(dst, src)
            except OSError as e2:
                errs.append(f"{dst}: {e2}")
        for dst, bk in reversed(moved):
            try:
                os.replace(bk, dst)
            except OSError as e2:
                errs.append(f"{bk} -> {dst}: {e2}")
        if errs:
            raise Fallo(f"la sustitucion fallo ({e}) y NO SE PUDO REVERTIR del todo: {errs}. "
                        f"Las versiones anteriores estan en {prev}.")
        raise Fallo(f"la sustitucion fallo ({e}); se ha revertido: db/ queda como estaba.")
    return prev


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", default=os.path.join(common.DB_DIR, "_rebuild"))
    ap.add_argument("--aesan-xlsx", default=AESAN_XLSX)
    ap.add_argument("--aesan-release", default=None,
                    help="release de AESAN (por defecto, la carpeta del xlsx: data/raw/aesan/<release>/)")
    ap.add_argument("--off-release", default=None, help="carpeta de data/raw/off/ (por defecto la mas reciente)")
    ap.add_argument("--countries", default="all", help="iso separados por comas (es,fr,us) o all")
    ap.add_argument("--skip-aesan", action="store_true", help="reutiliza db/products.db")
    ap.add_argument("--skip-silos", action="store_true", help="reutiliza db/off_<iso>.db")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--apply", action="store_true", help="sustituye los ficheros de db/ si todo da OK")
    ap.add_argument("--accept-app-changes", action="store_true",
                    help="permite sustituir caloria_food.db aunque su contenido cambie")
    ap.add_argument("--accept-off-changes", action="store_true",
                    help="permite sustituir planos OFF que pierden codigos")
    args = ap.parse_args()

    t_start = time.time()
    stage = os.path.abspath(args.stage)
    db = common.DB_DIR
    if os.path.dirname(stage) != db or not os.path.basename(stage).startswith("_rebuild"):
        sys.exit("ABORTADO: --stage debe ser una carpeta de db/ que empiece por '_rebuild' (p. ej. db/_rebuild).")
    iso_to_tag = {v: k for k, v in COUNTRY_ISO.items()}
    isos = sorted(iso_to_tag) if args.countries == "all" else [c.strip() for c in args.countries.split(",")]
    bad = [i for i in isos if i not in iso_to_tag]
    if bad:
        sys.exit(f"ABORTADO: paises desconocidos {bad}; validos: {','.join(sorted(iso_to_tag))}")
    if "es" not in isos:
        print("AVISO: sin 'es' no se regenera el juego de referencia.")
    aesan_release = args.aesan_release or os.path.basename(os.path.dirname(os.path.abspath(args.aesan_xlsx)))

    # Bloqueo: una sola ejecucion a la vez.
    try:
        fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        sys.exit(f"ABORTADO: ya hay un rebuild en curso ({LOCK}). Si no lo hay, borra ese fichero y repite.")
    os.write(fd, f"pid={os.getpid()} inicio={common.now_iso()}\n".encode())
    os.close(fd)

    report = {"inicio": common.now_iso(), "paises": isos, "opciones": vars(args), "pasos": {}}
    S = lambda name: os.path.join(stage, name)  # noqa: E731
    built = []          # ficheros de stage que se sustituiran con --apply

    @contextlib.contextmanager
    def step(name):
        t0 = time.time()
        print(name)
        report["pasos"][name] = "en curso"
        try:
            yield
        except Fallo:
            report["pasos"][name] = "NO OK"
            raise
        report["pasos"][name] = f"OK ({time.time() - t0:.0f} s)"

    def save_report():
        report["minutos"] = round((time.time() - t_start) / 60, 1)
        with open(S("REPORT.json"), "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=1)

    try:
        if os.path.exists(stage):
            shutil.rmtree(stage)          # solo la carpeta _rebuild* (comprobado arriba)
        os.makedirs(stage)
        try:
            with step("0. Descargas"):
                if not args.skip_aesan:
                    check_manifest(args.aesan_xlsx)
                    report["aesan_release"] = aesan_release
                if not args.skip_silos:
                    rel = args.off_release or latest_off_release()
                    dump = os.path.join(common.DATA_DIR, "raw", "off", rel, OFF_FILE)
                    check_manifest(dump)
                    report["off_release"] = rel

            with step("1. Tests unitarios"):
                parallel(args.jobs, [([t], t) for t in UNIT_TESTS])

            with step("2. AESAN"):
                if args.skip_aesan:
                    products = os.path.join(db, "products.db")
                    print("  (reutiliza db/products.db)")
                else:
                    products = S("products.db")
                    run(["load_aesan.py", args.aesan_xlsx, "--db", products, "--release", aesan_release],
                        f"load_aesan (release {aesan_release}) -> products.db")
                    run(["verify_db.py", "--db", products, "--samples", 200], "verify_db products.db")
                    built.append("products.db")
                run(["export_caloria.py", "--db", products, "--out", S("caloria_food.db")],
                    "export -> caloria_food.db")
                built.append("caloria_food.db")

            with step(f"3. OFF por pais ({len(isos)} silos)"):
                silo = {}
                if args.skip_silos:
                    for i in isos:
                        silo[i] = os.path.join(db, f"off_{i}.db")
                        if not os.path.exists(silo[i]):
                            raise Fallo(f"falta {silo[i]}; quita --skip-silos")
                    report["off_release_silos"] = sorted({str(silo_release(silo[i])) for i in isos})
                    print(f"  (reutiliza db/off_<iso>.db; volcado {report['off_release_silos']})")
                else:
                    for i in isos:
                        silo[i] = S(f"off_{i}.db")
                    parallel(args.jobs, [(["build_off.py", dump, "--country", iso_to_tag[i], "--db", silo[i],
                                           "--release", rel], f"build_off {iso_to_tag[i]} -> off_{i}.db")
                                         for i in isos])
                    parallel(args.jobs, [(["verify_db.py", "--db", silo[i]], f"verify_db off_{i}.db")
                                         for i in isos])
                    built += [f"off_{i}.db" for i in isos]

            with step("4. Planos OFF (hidratos por pais, textos, FTS5)"):
                parallel(args.jobs, [(["export_caloria.py", "--db", silo[i], "--out", S(f"food_off_{i}.db")],
                                      f"export -> food_off_{i}.db") for i in isos])
                built += [f"food_off_{i}.db" for i in isos]

            with step("5. Comprobacion de cada plano contra su origen"):
                checks = [(["check_flat.py", "--flat", S("caloria_food.db"), "--src", products,
                            "--json", S("check_caloria_food.json")], "check_flat caloria_food.db")]
                checks += [(["check_flat.py", "--flat", S(f"food_off_{i}.db"), "--src", silo[i],
                             "--json", S(f"check_food_off_{i}.json")], f"check_flat food_off_{i}.db")
                           for i in isos]
                parallel(args.jobs, checks)

            if "es" in isos:
                with step("6. Juego de referencia"):
                    run(["build_reference_es.py", "--aesan", S("caloria_food.db"), "--off-flat",
                         S("food_off_es.db"), "--off-silo", silo["es"], "--out", S("food_off_ref_es.db")],
                        "build_reference_es")
                    run(["test_reference.py"], "test_reference (ficheros nuevos)", env={"BBDD_DB_DIR": stage})
                    built.append("food_off_ref_es.db")

            with step("7. Comparacion con lo actual"):
                code, _ = run(["compare_flat.py", "--old", os.path.join(db, "caloria_food.db"),
                               "--new", S("caloria_food.db"), "--json", S("compare_caloria_food.json")],
                              "compare_flat caloria_food.db", ok_codes=(0, 2))
                report["app_cambia"] = code == 2
                print("    caloria_food.db: " + ("SIN cambios de contenido." if code == 0
                                                 else "CAMBIA: revisa " + S("compare_caloria_food.json")))
                tasks = [(["compare_flat.py", "--old", os.path.join(db, f"food_off_{i}.db"), "--new",
                           S(f"food_off_{i}.db"), "--codes-only", "--json", S(f"compare_food_off_{i}.json")],
                          f"compare_flat food_off_{i}.db", None, (0, 2)) for i in isos
                         if os.path.exists(os.path.join(db, f"food_off_{i}.db"))]
                parallel(args.jobs, tasks)
                lost = {}
                for i in isos:
                    p = S(f"compare_food_off_{i}.json")
                    if os.path.exists(p):
                        with open(p, encoding="utf-8") as fh:
                            n = json.load(fh).get("codigos_que_desaparecen", 0)
                        if n:
                            lost[f"food_off_{i}.db"] = n
                report["off_codigos_que_desaparecen"] = lost
                print("    planos OFF: " + ("ninguno pierde codigos." if not lost
                                            else f"PIERDEN codigos: {lost}"))
            report["resultado"] = "OK"
        except Fallo as e:
            report["resultado"] = f"NO OK: {e}"
        save_report()

        print(f"\nRESULTADO: {report['resultado']} ({report['minutos']} min). Informe: {S('REPORT.json')}")
        if report["resultado"] != "OK":
            print("No se ha sustituido nada en db/.")
            sys.exit(1)
        if not args.apply:
            print("No se ha sustituido nada en db/ (falta --apply).")
            return
        if report.get("app_cambia") and not args.accept_app_changes:
            print("caloria_food.db cambia de contenido: revisa la comparacion y repite con --accept-app-changes.")
            sys.exit(1)
        if report.get("off_codigos_que_desaparecen") and not args.accept_off_changes:
            print("Algun plano OFF pierde codigos: revisa compare_food_off_*.json y repite con --accept-off-changes.")
            sys.exit(1)

        print("8. Sustitucion")
        try:
            prev = apply_atomic(stage, db, built, time.strftime("%Y%m%d_%H%M%S"))
        except Fallo as e:
            report["sustitucion"] = f"NO OK: {e}"
            save_report()
            print(f"RESULTADO DE LA SUSTITUCION: NO OK: {e}")
            sys.exit(1)
        report["sustitucion"] = f"OK: {len(built)} ficheros; anteriores en {prev}"
        save_report()
        shutil.copy2(S("REPORT.json"), os.path.join(prev, "REPORT.json"))
        for name in built:
            print(f"  {name}")
        print(f"Sustituidos {len(built)} ficheros. Versiones anteriores en {prev}.")
        print(f"Cuando lo hayas revisado, puedes borrar {stage} y {prev}.")
    finally:
        with contextlib.suppress(OSError):
            os.remove(LOCK)


if __name__ == "__main__":
    main()
