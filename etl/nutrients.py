"""Vocabulario de nutrientes y mapeos por fuente.

Fuentes: AESAN (products.db) y Open Food Facts (silos off_<iso>.db). FDC se
descarto del proyecto el 2026-12-01.

  * Hidratos: se cargan los "disponibles" de la UE (Reglamento 1169/2011, Anexo I),
    que EXCLUYEN la fibra -> carbohydrate_available.
  * Sal vs sodio: la UE declara SAL (g). No se convierte sal<->sodio; se guarda lo
    declarado con su unidad (OFF trae sodio en g; el sodio de AESAN no se carga).

Base de los valores: por 100 g o 100 ml segun el producto (1169/2011, Art. 32).
"""
from __future__ import annotations

# Vocabulario canonico de codigos de nutriente.
NUTRIENT_LABELS = {
    "energy_kcal":                "Energia (kcal)",
    "energy_kj":                  "Energia (kJ)",
    "fat":                        "Grasas totales",
    "saturated_fat":              "Grasas saturadas",
    "carbohydrate_available":     "Hidratos de carbono (disponibles, UE)",
    "carbohydrate_off_unverified": "Hidratos (campo 'carbohydrates' de OFF; tipo sin confirmar)",
    "carbohydrate_total":         "Hidratos totales (incluyen fibra)",
    "sugars":                     "Azucares",
    "fiber":                      "Fibra alimentaria",
    "protein":                    "Proteinas",
    "sodium":                     "Sodio",
    "salt":                       "Sal",
}

# AESAN: indice de columna (0-based) -> (codigo canonico, unidad declarada)
# NOTA: NO se carga la columna 23 (Sodio): es una columna poco fiable (138 de 149
# valores valen exactamente 99, mediana sodio/sal ~1100, imposibles). La UE declara
# SAL (columna 22), que es la cifra valida y la que se carga.
AESAN_COLUMNS = {
    15: ("energy_kj",              "kJ"),
    16: ("energy_kcal",            "kcal"),
    17: ("fat",                    "g"),
    18: ("saturated_fat",          "g"),
    19: ("carbohydrate_available", "g"),
    20: ("sugars",                 "g"),
    21: ("protein",                "g"),
    22: ("salt",                   "g"),
    27: ("fiber",                  "g"),
}

# Unidad canonica por codigo: un unico codigo -> una sola unidad en toda la BD, para
# que la consulta federada no mezcle mg y g del mismo concepto.
CANONICAL_UNIT = {
    "energy_kcal":                "kcal",
    "energy_kj":                  "kJ",
    "fat":                        "g",
    "saturated_fat":              "g",
    "carbohydrate_available":     "g",
    "carbohydrate_off_unverified": "g",
    "carbohydrate_total":         "g",
    "sugars":                     "g",
    "fiber":                      "g",
    "protein":                    "g",
    "sodium":                     "g",
    "salt":                       "g",
}


# Open Food Facts (silo separado): nombre de columna CSV -> (codigo canonico, unidad)
# Open Food Facts (silos separados): columna CSV -> (codigo canonico, unidad).
# Segun la taxonomia oficial de OFF (taxonomies/nutrients.txt), "carbohydrates" NO
# incluye fibra y "carbohydrates-total" SI. Pero en los datos reales el campo
# "carbohydrates" mezcla ambos conceptos (p. ej. en EE. UU. se suele teclear ahi el
# "Total Carbohydrate" de la etiqueta). Por eso se guarda como
# carbohydrate_off_unverified y se interpreta al exportar el plano segun la norma
# de etiquetado del pais (classify_off_carbs). Medido el 2026-12-01.
OFF_COLUMNS = {
    "energy-kcal_100g":   ("energy_kcal",            "kcal"),
    "energy-kj_100g":     ("energy_kj",              "kJ"),
    "fat_100g":           ("fat",                    "g"),
    "saturated-fat_100g": ("saturated_fat",          "g"),
    "carbohydrates_100g":       ("carbohydrate_off_unverified", "g"),
    "carbohydrates-total_100g": ("carbohydrate_total",          "g"),
    "sugars_100g":        ("sugars",                 "g"),
    "fiber_100g":         ("fiber",                  "g"),
    "proteins_100g":      ("protein",                "g"),
    "salt_100g":          ("salt",                   "g"),
    "sodium_100g":        ("sodium",                 "g"),
}


# Hidratos de OFF segun la NORMA DE ETIQUETADO del pais del silo (opcion C,
# decision del propietario 2026-12-01). La energia NO sirve para decidirlo: medido
# contra AESAN (23.074 productos con hidratos en AESAN y en OFF Espana, cruzados por
# GTIN-14 normalizado; por codigo del plano son 24.040), la correccion por energia
# estropeaba 379 de 606 productos; y en EE. UU. las kcal suelen calcularse con 4 kcal/g
# sobre el total, asi que las dos hipotesis empatan.
#   sin_fibra: "hidratos" excluye la fibra por ley -> dato tal cual.
#       UE (Reglamento 1169/2011, anexo XIV) y quien lo aplica: EEE (NO), Reino Unido
#       (1169/2011 retenido), Suiza (OIDAl). Australia y Nueva Zelanda: FSANZ Standard
#       1.2.8 (hidratos por diferencia restando la fibra).
#   total: el "total carbohydrate" de la etiqueta INCLUYE la fibra por ley -> H - F.
#       EE. UU. (21 CFR 101.9(c)(6)), Canada (Food and Drug Regulations, B.01.401).
#   desconocido: norma no comprobada o datos mezclados (p. ej. Japon) -> dato tal
#       cual, marcado sin_confirmar.
# Medido con verdad conocida (productos con carbohydrates y carbohydrates-total):
# restar la fibra acierta el 86 % en EE. UU. (545) y el 92 % en Canada (181); en
# Japon, dejar el dato acierta el 81 % (102).
CARBS_FIBER_ZERO_MAX = 0.5   # fibra < 0,5 g/100 g: con o sin fibra la cifra es la misma

LABEL_REGIME_SIN_FIBRA = {
    "austria", "belgium", "bulgaria", "czech-republic", "denmark", "finland", "france",
    "germany", "greece", "hungary", "ireland", "italy", "lithuania", "luxembourg",
    "netherlands", "poland", "portugal", "romania", "spain", "sweden",      # UE
    "norway", "united-kingdom", "switzerland",                              # EEE / retenido / CH
    "australia", "new-zealand",                                             # FSANZ 1.2.8
}
LABEL_REGIME_TOTAL = {"united-states", "canada"}


def label_regime(market_country: str) -> str:
    """Regimen de etiquetado a partir de la etiqueta OFF del pais ('spain') o del
    nombre guardado en canonical_product.market_country ('United States')."""
    tag = (market_country or "").strip().lower().replace("en:", "").replace(" ", "-")
    if tag in LABEL_REGIME_SIN_FIBRA:
        return "sin_fibra"
    if tag in LABEL_REGIME_TOTAL:
        return "total"
    return "desconocido"


def classify_off_carbs(carbs, fiber, regime):
    """Devuelve (valor, calidad, motivo) para los hidratos de OFF.

    valor = hidratos disponibles (sin fibra) en g/100 g, o None si no hay dato.
    calidad:
      "verificado"    fibra < 0,5 g: los dos conceptos dan la misma cifra.
      "norma"         la ley del pais fija el concepto: tal cual (sin_fibra) o H - F (total).
      "sin_confirmar" no se puede saber: dato tal cual.
      None            sin dato.
    Nunca se suma la fibra.
    """
    if carbs is None:
        return None, None, "sin_hidratos"
    if fiber is not None and fiber < CARBS_FIBER_ZERO_MAX:
        return carbs, "verificado", "fibra_0"
    if regime == "sin_fibra":
        return carbs, "norma", "norma_sin_fibra"
    if regime == "total":
        if fiber is None:
            return carbs, "sin_confirmar", "total_sin_fibra_declarada"
        if carbs - fiber < 0:
            return carbs, "sin_confirmar", "incoherente"
        return round(carbs - fiber, 2), "norma", "norma_total_resta_fibra"
    return carbs, "sin_confirmar", "pais_sin_norma_confirmada"


def label(code: str) -> str:
    return NUTRIENT_LABELS.get(code, code)
