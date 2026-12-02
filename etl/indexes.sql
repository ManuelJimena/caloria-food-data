-- Indices. build_off.py los aplica DESPUES de la carga masiva (no penaliza los
-- INSERT); load_aesan.py, ANTES (busca cada GTIN-14 al cargar; son 29k filas).
--
-- NOTA: no se usa un indice UNIQUE sobre (scheme, normalized_value). Bloquearia
-- que una segunda fuente (p.ej. DSLD) afirme el mismo GTIN. La unicidad real que
-- importa -ningun GTIN normalizado apunta a mas de un producto- la comprueba
-- verify_db.py (GROUP BY normalized_value HAVING COUNT(DISTINCT product_id)>1).

CREATE INDEX IF NOT EXISTS idx_sr_native
    ON source_record (source_id, source_native_id);

CREATE INDEX IF NOT EXISTS idx_sr_product
    ON source_record (product_id);

CREATE INDEX IF NOT EXISTS idx_identifier_normalized
    ON product_identifier (normalized_value);

CREATE INDEX IF NOT EXISTS idx_identifier_raw
    ON product_identifier (raw_value);

CREATE INDEX IF NOT EXISTS idx_identifier_product
    ON product_identifier (product_id);

CREATE INDEX IF NOT EXISTS idx_assertion_product
    ON attribute_assertion (product_id, field_name);

CREATE INDEX IF NOT EXISTS idx_nutrient_product
    ON product_nutrient (product_id);
