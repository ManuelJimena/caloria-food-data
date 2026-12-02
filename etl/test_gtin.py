"""Tests de etl/gtin.py. Ejecutar desde el directorio etl/:  python test_gtin.py"""
import os
import sys
import unittest

# Funciona tambien con python -I (modo aislado no anade el directorio del script).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtin import normalize, gtin_checksum_valid  # noqa: E402


class TestChecksum(unittest.TestCase):
    def test_valid_upc_a(self):
        # UPC-A con digito de control correcto (cuerpo 04900000634 -> check 6).
        self.assertTrue(gtin_checksum_valid("049000006346"))

    def test_valid_ean13(self):
        # EAN-13 valido de ejemplo con checksum correcto.
        self.assertTrue(gtin_checksum_valid("4006381333931"))

    def test_invalid_checksum(self):
        self.assertFalse(gtin_checksum_valid("049000006347"))

    def test_non_digits(self):
        self.assertFalse(gtin_checksum_valid("abcd"))


class TestNormalize(unittest.TestCase):
    def test_leading_zeros_preserved_in_raw(self):
        n = normalize("0049000006346")  # 13 digitos con cero a la izquierda
        self.assertEqual(n.raw, "0049000006346")
        self.assertEqual(n.original_length, 13)

    def test_12_and_13_pad_to_same_gtin14(self):
        n12 = normalize("049000006346")       # 12 digitos
        n13 = normalize("0049000006346")      # 13 digitos (mismo valor con cero)
        self.assertEqual(n12.normalized_value, "00049000006346")
        self.assertEqual(n13.normalized_value, "00049000006346")
        self.assertEqual(n12.normalized_value, n13.normalized_value)

    def test_14_unchanged(self):
        n = normalize("00049000006346")
        self.assertEqual(n.scheme, "GTIN-14")
        self.assertEqual(n.normalized_value, "00049000006346")

    def test_8_digit_not_expanded(self):
        # EAN-8 valido: no debe expandirse a GTIN-14 (ambiguedad con UPC-E).
        n = normalize("96385074")
        self.assertEqual(n.scheme, "GTIN-8")
        self.assertIsNone(n.normalized_value)
        self.assertTrue(n.checksum_valid)

    def test_8_digit_failing_ean8_checksum_is_none(self):
        # 8 digitos que no cuadran como EAN-8: puede ser UPC-E, cuyo mod-10 no
        # aplica. checksum_valid debe ser None (desconocido), no False.
        n = normalize("96385070")
        self.assertEqual(n.scheme, "GTIN-8")
        self.assertIsNone(n.normalized_value)
        self.assertIsNone(n.checksum_valid)

    def test_strips_spaces_and_hyphens(self):
        n = normalize(" 0 49000-006346 ")
        self.assertEqual(n.normalized_value, "00049000006346")

    def test_invalid_checksum_flagged_not_dropped(self):
        n = normalize("049000006347")  # checksum malo
        self.assertEqual(n.scheme, "GTIN-12")
        self.assertIsNotNone(n.normalized_value)   # se normaliza igualmente
        self.assertFalse(n.checksum_valid)         # pero se marca invalido

    def test_non_numeric(self):
        n = normalize("N/A")
        self.assertEqual(n.scheme, "UNKNOWN")
        self.assertIsNone(n.normalized_value)

    def test_weird_length(self):
        n = normalize("12345")
        self.assertEqual(n.scheme, "UNKNOWN")
        self.assertIsNone(n.normalized_value)


if __name__ == "__main__":
    unittest.main(verbosity=2)
