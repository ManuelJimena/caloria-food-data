r"""Orquestador: construye la BD propietaria (solo AESAN) en un fichero nuevo y la
verifica. No toca products.db hasta que tu decidas sustituirlo (evita el bloqueo de
Windows si la BD esta abierta).

Fuente propietaria (comercial, sin copyleft): AESAN (aviso legal). FDC se descarto
del proyecto el 2026-12-01. Open Food Facts NO entra aqui: va en sus silos ODbL
separados (build_off.py).

Uso:
  python -I build_all.py --aesan-xlsx <xlsx> --db ..\db\products_build.db
    [--aesan-limit N] [--skip-verify]
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

ETL = os.path.dirname(os.path.abspath(__file__))


def run(script, *script_args):
    cmd = [sys.executable, "-I", os.path.join(ETL, script), *map(str, script_args)]
    print(f"\n>>> {' '.join(cmd)}")
    subprocess.run(cmd, check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--aesan-xlsx", required=True)
    ap.add_argument("--db", required=True)
    ap.add_argument("--aesan-limit", type=int, default=0)
    ap.add_argument("--skip-verify", action="store_true")
    args = ap.parse_args()

    # load_aesan.py crea la BD desde cero (solo sustituye una BD que sea solo AESAN).
    run("load_aesan.py", args.aesan_xlsx, "--db", args.db, "--limit", args.aesan_limit)
    if not args.skip_verify:
        run("verify_db.py", "--db", args.db, "--samples", 200)
    print(f"\nConstruccion terminada: {args.db}")
    print("Si verify_db dio OK, sustituye products.db por este fichero.")


if __name__ == "__main__":
    main()
