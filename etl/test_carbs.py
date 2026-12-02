"""Tests de la regla de hidratos OFF por norma de etiquetado (opcion C)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from nutrients import classify_off_carbs as c, label_regime  # noqa: E402


class TestLabelRegime(unittest.TestCase):
    def test_regimenes(self):
        self.assertEqual(label_regime("Spain"), "sin_fibra")
        self.assertEqual(label_regime("en:united-kingdom"), "sin_fibra")
        self.assertEqual(label_regime("New Zealand"), "sin_fibra")
        self.assertEqual(label_regime("United States"), "total")
        self.assertEqual(label_regime("canada"), "total")
        self.assertEqual(label_regime("Japan"), "desconocido")
        self.assertEqual(label_regime(None), "desconocido")


class TestClassifyOffCarbs(unittest.TestCase):
    def test_sin_hidratos(self):
        for r in ("sin_fibra", "total", "desconocido"):
            self.assertEqual(c(None, 3, r), (None, None, "sin_hidratos"))

    def test_fibra_cero_verificado(self):
        for r in ("sin_fibra", "total", "desconocido"):
            self.assertEqual(c(50, 0.4, r), (50, "verificado", "fibra_0"))

    def test_ue_tal_cual(self):
        self.assertEqual(c(60, 10, "sin_fibra"), (60, "norma", "norma_sin_fibra"))
        self.assertEqual(c(60, None, "sin_fibra"), (60, "norma", "norma_sin_fibra"))

    def test_total_resta_fibra(self):
        self.assertEqual(c(70, 10, "total"), (60, "norma", "norma_total_resta_fibra"))
        self.assertEqual(c(70.3, 10.1, "total")[:2], (60.2, "norma"))

    def test_total_sin_fibra_declarada(self):
        self.assertEqual(c(70, None, "total"), (70, "sin_confirmar", "total_sin_fibra_declarada"))

    def test_total_incoherente(self):
        self.assertEqual(c(2, 10, "total"), (2, "sin_confirmar", "incoherente"))

    def test_pais_desconocido(self):
        self.assertEqual(c(60, 10, "desconocido"), (60, "sin_confirmar", "pais_sin_norma_confirmada"))

    def test_nunca_suma_fibra(self):
        for r in ("sin_fibra", "total", "desconocido"):
            for f in (None, 0, 0.6, 5, 30):
                v = c(40, f, r)[0]
                self.assertLessEqual(v, 40)


if __name__ == "__main__":
    unittest.main(verbosity=2)
