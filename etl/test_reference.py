"""Tests del juego de referencia db/food_off_ref_es.db (build_reference_es.py).

Comprueban que el fichero es correcto de verdad, no solo que existe:
  * cada valor esperado es identico al de caloria_food.db (AESAN, oficial);
  * cada producto coincide con OFF dentro del criterio guardado en meta;
  * aplicar la regla de la app (classify_off_carbs, regimen de Espana) a los valores
    crudos de OFF da los hidratos esperados;
  * el lookup de la app (normalizeScanned del codigo de OFF) encuentra el producto;
  * el indice FTS5 esta poblado igual que en caloria_food.db;
  * integridad, recuentos y licencia.
Los valores coinciden dentro de la tolerancia de meta.criterion, no al decimal.
Uso:  python test_reference.py   (BBDD_DB_DIR=<carpeta> para probar otra carpeta)
"""
import json
import os
import sqlite3
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
import gtin  # noqa: E402
from nutrients import classify_off_carbs, label_regime  # noqa: E402

# BBDD_DB_DIR permite probar los ficheros de una carpeta de preparacion (rebuild.py).
DB_DIR = os.environ.get("BBDD_DB_DIR") or common.DB_DIR
REF = os.path.join(DB_DIR, "food_off_ref_es.db")
APP = os.path.join(DB_DIR, "caloria_food.db")
COLS = ("code, code_raw, name, name_norm, brand, caloriesPer100g, proteinPer100g, "
        "fatPer100g, carbsPer100g, sugarsPer100g, saturatedFatPer100g, saltPer100g, "
        "fiberPer100g, source, last_updated")
OFF_KEY = {"caloriesPer100g": "energy-kcal_100g", "proteinPer100g": "proteins_100g",
           "fatPer100g": "fat_100g", "carbsPer100g": "carbohydrates_100g",
           "sugarsPer100g": "sugars_100g", "saturatedFatPer100g": "saturated-fat_100g",
           "saltPer100g": "salt_100g", "fiberPer100g": "fiber_100g"}


@unittest.skipUnless(os.path.exists(REF), f"falta {REF}: ejecuta build_reference_es.py")
class TestReferenceEs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ref = common.connect_ro(REF)
        cls.meta = dict(cls.ref.execute("SELECT key, value FROM meta"))
        cls.food = {r[0]: r for r in cls.ref.execute(f"SELECT {COLS} FROM food")}
        cls.inp = {c: json.loads(j) for c, j in
                   cls.ref.execute("SELECT code, nutriments FROM off_input")}
        cls.names = COLS.replace(" ", "").split(",")

    def test_integridad_y_recuentos(self):
        self.assertEqual(self.ref.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(self.meta["kind"], "reference_es")
        self.assertEqual(self.meta["license"], "ODbL-1.0")
        counts = json.loads(self.meta["counts"])
        self.assertEqual(counts["coinciden"], len(self.food))
        self.assertGreater(len(self.food), 1000)
        self.assertEqual(set(self.food), set(self.inp))
        self.assertEqual({r[13] for r in self.food.values()}, {"AESAN"})

    def test_esperado_identico_a_la_app(self):
        app = common.connect_ro(APP)
        diff = 0
        for code, row in self.food.items():
            a = app.execute(f"SELECT {COLS} FROM food WHERE code=?", (code,)).fetchone()
            if a != row:
                diff += 1
        app.close()
        self.assertEqual(diff, 0)

    def test_off_coincide_con_criterio(self):
        crit = json.loads(self.meta["criterion"])
        rel = crit["rel_tol"]
        fallos = []
        for code, row in self.food.items():
            r = dict(zip(self.names, row))
            n = self.inp[code]
            for col, (tol, required) in crit["checks"].items():
                exp = r[col]
                got = n.get(OFF_KEY[col])
                if col == "caloriesPer100g" and got is None and n.get("energy-kj_100g") is not None:
                    got = n["energy-kj_100g"] / 4.184
                if exp is None or got is None:
                    if required:
                        fallos.append((code, col, "falta"))
                    continue
                if abs(exp - got) > max(tol, rel * abs(exp)):
                    fallos.append((code, col, exp, got))
        self.assertEqual(fallos[:5], [])

    def test_lookup_por_codigo_de_off(self):
        # Misma regla que normalizeScanned() de la app (INTEGRACION_CALORIA.md, sec. 3).
        def normalize_scanned(raw):
            cleaned = "".join(ch for ch in raw if ch.isdigit())
            return cleaned.rjust(14, "0") if 6 <= len(cleaned) <= 14 else cleaned
        fallos = []
        for code, raw in self.ref.execute("SELECT code, off_code_raw FROM off_input"):
            got = normalize_scanned(raw)
            if got != code or self.ref.execute(
                    "SELECT 1 FROM food WHERE code=?", (got,)).fetchone() is None:
                fallos.append((raw, got, code))
        self.assertEqual(fallos[:5], [])
        # Coherente con la normalizacion del pipeline.
        self.assertTrue(all(gtin.clean(r) for r in
                            (x[0] for x in self.ref.execute("SELECT off_code_raw FROM off_input"))))

    def test_fts5_poblado(self):
        # Con content='food', COUNT(*) FROM food_fts lee la tabla food, no el indice.
        # food_fts_docsize tiene una fila por documento realmente indexado.
        n_idx = self.ref.execute("SELECT COUNT(*) FROM food_fts_docsize").fetchone()[0]
        self.assertEqual(n_idx, len(self.food))
        name = next(iter(self.food.values()))[2]
        word = max(name.split(), key=len)
        hits = self.ref.execute("SELECT COUNT(*) FROM food_fts WHERE food_fts MATCH ?",
                                ('"' + word.replace('"', '') + '"',)).fetchone()[0]
        self.assertGreater(hits, 0)

    def test_regla_de_hidratos_da_lo_esperado(self):
        regime = label_regime("Spain")
        self.assertEqual(regime, "sin_fibra")
        crit = json.loads(self.meta["criterion"])
        tol = crit["checks"]["carbsPer100g"][0]
        fallos = []
        for code, row in self.food.items():
            exp = dict(zip(self.names, row))["carbsPer100g"]
            n = self.inp[code]
            val, quality, _ = classify_off_carbs(n.get("carbohydrates_100g"), n.get("fiber_100g"), regime)
            if quality not in ("verificado", "norma") or abs(val - exp) > max(tol, crit["rel_tol"] * exp):
                fallos.append((code, exp, val, quality))
        self.assertEqual(fallos[:5], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
