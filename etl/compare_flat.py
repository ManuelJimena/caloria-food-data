r"""Compara un plano nuevo con el actual antes de sustituirlo.

Uso:  python -I compare_flat.py --old ../db/caloria_food.db --new <nuevo.db> [--json salida.json]

Informa (no decide): columnas, filas y rowid; codigos que desaparecen o aparecen;
diferencias por columna; cambios de texto que no son solo de caso; y si 6 busquedas
FTS5 devuelven los mismos rowid en el mismo orden. Salida 0 = identico en contenido,
2 = hay diferencias (revisarlas), 1 = error.

--codes-only: solo columnas, filas y codigos (poca memoria; para planos OFF grandes).
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

QUERIES = ("leche", "hacendado", "chocolate negro", "jamon", "yogur*", "pan")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", required=True)
    ap.add_argument("--new", required=True)
    ap.add_argument("--json", default=None)
    ap.add_argument("--codes-only", action="store_true")
    args = ap.parse_args()
    if not os.path.exists(args.old):
        print(f"No existe {args.old}: no hay version anterior con la que comparar.")
        sys.exit(2)
    a, b = common.connect_ro(args.old), common.connect_ro(args.new)
    ca = [r[1] for r in a.execute("PRAGMA table_info(food)")]
    cb = [r[1] for r in b.execute("PRAGMA table_info(food)")]
    rep = {"columnas_iguales": ca == cb}
    codes_a = {r[0] for r in a.execute("SELECT code FROM food")}
    codes_b = {r[0] for r in b.execute("SELECT code FROM food")}
    rep["codigos_que_desaparecen"] = len(codes_a - codes_b)
    rep["codigos_nuevos"] = len(codes_b - codes_a)
    rep["ejemplos_desaparecen"] = sorted(codes_a - codes_b)[:5]
    if args.codes_only:
        rep["filas"] = [len(codes_a), len(codes_b)]
        same = ca == cb and codes_a == codes_b
        rep["identico_en_codigos"] = same
        if args.json:
            with open(args.json, "w", encoding="utf-8") as fh:
                json.dump(rep, fh, ensure_ascii=False, indent=1)
        print(json.dumps(rep, ensure_ascii=False))
        sys.exit(0 if same else 2)
    A = {r[0]: r[1:] for r in a.execute(f"SELECT rowid, {', '.join(ca)} FROM food")}
    B = {r[0]: r[1:] for r in b.execute(f"SELECT rowid, {', '.join(ca)} FROM food")} if ca == cb else {}
    rep["filas"] = [len(A), len(B)]
    rep["rowid_iguales"] = set(A) == set(B)
    diff = {c: 0 for c in ca}
    not_case = 0
    examples = []
    for k in set(A) & set(B):
        for i, c in enumerate(ca):
            if A[k][i] != B[k][i]:
                diff[c] += 1
                if c in ("name", "brand") and (A[k][i] or "").casefold() != (B[k][i] or "").casefold():
                    not_case += 1
                if len(examples) < 5:
                    examples.append((c, A[k][i], B[k][i]))
    rep["diferencias_por_columna"] = {c: n for c, n in diff.items() if n}
    rep["texto_cambio_no_de_caso"] = not_case
    rep["ejemplos"] = examples
    fts = {}
    for q in QUERIES:
        try:
            ra = [r[0] for r in a.execute("SELECT rowid FROM food_fts WHERE food_fts MATCH ? "
                                          "ORDER BY bm25(food_fts) LIMIT 50", (q,))]
            rb = [r[0] for r in b.execute("SELECT rowid FROM food_fts WHERE food_fts MATCH ? "
                                          "ORDER BY bm25(food_fts) LIMIT 50", (q,))]
            fts[q] = ra == rb
        except Exception as e:  # noqa: BLE001
            fts[q] = f"error: {e}"
    rep["fts_mismo_resultado"] = fts
    same = (rep["columnas_iguales"] and rep["rowid_iguales"] and not rep["diferencias_por_columna"]
            and codes_a == codes_b)
    rep["identico"] = same
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(rep, fh, ensure_ascii=False, indent=1)
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    sys.exit(0 if same else 2)


if __name__ == "__main__":
    main()
