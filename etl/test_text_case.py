"""Tests de etl/text_case.py.  Uso:  python test_text_case.py"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from text_case import ACRONYMS_ES, normalize_brand, normalize_name, text_mode  # noqa: E402


class TestMode(unittest.TestCase):
    def test_modes(self):
        self.assertEqual(text_mode("LECHE ENTERA"), "caps")
        self.assertEqual(text_mode("leche entera"), "lower")
        self.assertEqual(text_mode("Leche entera"), "mixed")
        self.assertEqual(text_mode("MONT-PALAU (Mercadona) CORTEZA DE CERDO BOLSA"), "caps")
        self.assertEqual(text_mode("1234"), "none")
        self.assertEqual(text_mode(None), "none")


class TestBrand(unittest.TestCase):
    def test_caps(self):
        self.assertEqual(normalize_brand("HACENDADO"), "Hacendado")
        self.assertEqual(normalize_brand("EL CORTE INGLES"), "El Corte Ingles")
        self.assertEqual(normalize_brand("CASA DE LA ABUELA"), "Casa de la Abuela")
        self.assertEqual(normalize_brand("MONT-PALAU (Mercadona)"), "Mont-Palau (Mercadona)")
        self.assertEqual(normalize_brand("L'ESTIU"), "L'Estiu")
        self.assertEqual(normalize_brand("DR.OETKER RISTORANTE"), "Dr.Oetker Ristorante")
        self.assertEqual(normalize_brand("CORP. ALIMENTARIA DE GUISSONA S.A."),
                         "Corp. Alimentaria de Guissona S.A.")
        self.assertEqual(normalize_brand("LA VACA QUE RIE"), "La Vaca que Rie")

    def test_lower(self):
        self.assertEqual(normalize_brand("carrefour bio"), "Carrefour Bio")

    def test_mixed_unchanged(self):
        self.assertEqual(normalize_brand("Trader Joe's"), "Trader Joe's")
        self.assertEqual(normalize_brand("leng-d'Or"), "leng-d'Or")
        self.assertEqual(normalize_brand("Land O Lakes"), "Land O Lakes")

    def test_acronyms_with_hyphen(self):
        self.assertEqual(normalize_brand("WD-40"), "WD-40")
        self.assertEqual(normalize_brand("AP-HP"), "AP-HP")

    def test_acronyms_kept_when_brand_is_mixed(self):
        self.assertEqual(normalize_brand("Daff MRE"), "Daff MRE")
        self.assertEqual(normalize_brand("Potts BAKERS"), "Potts Bakers")   # 6 letras: palabra
        self.assertIsNone(normalize_brand(None))


class TestName(unittest.TestCase):
    def test_brand_prefix(self):
        self.assertEqual(normalize_name("HACENDADO SNACK DE TRIGO BOLSA", "HACENDADO"),
                         "Hacendado snack de trigo bolsa")
        self.assertEqual(normalize_name("EL CORTE INGLES SELECTION MAGDALENA", "EL CORTE INGLES SELECTION"),
                         "El Corte Ingles Selection magdalena")

    def test_without_brand(self):
        self.assertEqual(normalize_name("LECHE ENTERA SIN LACTOSA"), "Leche entera sin lactosa")
        self.assertEqual(normalize_name("aceitunas negras"), "Aceitunas negras")
        self.assertEqual(normalize_name("5 bocadillos"), "5 bocadillos")

    def test_keeps_acronyms_and_vitamins(self):
        self.assertEqual(normalize_name("LECHE UHT CON VITAMINAS A, D Y E"),
                         "Leche UHT con vitaminas A, D y E")
        self.assertEqual(normalize_name("BEBIDA CON VITAMINA B6 Y B12"), "Bebida con vitamina B6 y B12")
        self.assertEqual(normalize_name("PATATAS SABOR BBQ"), "Patatas sabor BBQ")

    def test_do_only_when_requested(self):
        self.assertEqual(normalize_name("BIFES DO LOMBO"), "Bifes do lombo")
        self.assertEqual(normalize_name("JAMON CURADO DO TERUEL", extra_acronyms=ACRONYMS_ES),
                         "Jamon curado DO teruel")

    def test_keeps_mixed_tokens(self):
        self.assertEqual(normalize_name("MONT-PALAU (Mercadona) CORTEZA DE CERDO", "MONT-PALAU (Mercadona)"),
                         "Mont-Palau (Mercadona) corteza de cerdo")

    def test_mixed_unchanged(self):
        self.assertEqual(normalize_name("Oreo thin crisps", "Nabisco"), "Oreo thin crisps")
        self.assertEqual(normalize_name("Turkey BLT on Sourdough"), "Turkey BLT on Sourdough")
        self.assertEqual(normalize_name("3:1 PRO Recovery ST"), "3:1 PRO Recovery ST")

    def test_only_case_changes(self):
        for s in ("HACENDADO SNACK DE TRIGO", "PIÑA EN ALMÍBAR", "IT'S CHICKENLICIOUS! TIRA POLLO",
                  "LA SIRENA KE COMO HOY? RISOTTO", "S/AZUCR CHCLT 10KCAL."):
            self.assertEqual(normalize_name(s, "HACENDADO").casefold(), s.casefold())
        # La unica letra que cambia es la I turca con punto (su minuscula es "i").
        self.assertEqual(normalize_name("ÇİLEK").replace("i", "İ").casefold(), "ÇİLEK".casefold())

    def test_irreversible_letters_unchanged(self):
        self.assertEqual(normalize_name("ık"), "ık")            # i turca sin punto
        self.assertEqual(normalize_name("İSTANBUL KEBAP"), "İstanbul kebap")
        self.assertEqual(normalize_name("SÜTAŞ ÇİLEKLİ PUDİNG"), "Sütaş çilekli puding")
        self.assertEqual(normalize_name("STRASSE"), "Strasse")
        self.assertEqual(normalize_name("straße"), "Straße")
        self.assertEqual(normalize_name("ΦΥΣΤΙΚΟΜΠΑΛΕΣ"), "Φυστικομπαλες")   # sigma final
        self.assertEqual(normalize_name("პეჩენია"), "პეჩენია")               # georgiano: sin inicial
        self.assertEqual(normalize_brand("მაწონი სვანური"), "მაწონი სვანური")

    def test_idempotent(self):
        for s, b in (("HACENDADO SNACK DE TRIGO", "HACENDADO"), ("leche entera", None),
                     ("LECHE UHT CON VITAMINAS A Y D", None)):
            once = normalize_name(s, b)
            self.assertEqual(normalize_name(once, normalize_brand(b)), once)


if __name__ == "__main__":
    unittest.main(verbosity=2)
