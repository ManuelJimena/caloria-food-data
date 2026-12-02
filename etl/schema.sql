-- Esquema de la base de datos comercial de productos (federada, con procedencia).
--
-- Principios (ver data/deep-research-report.md):
--   * El codigo de barras NUNCA es clave primaria.
--   * Cada dato conserva su origen (source_record), su licencia y su fecha.
--   * Un producto canonico agrupa varios registros de origen y varios identificadores.
--   * Los atributos se guardan como afirmaciones (attribute_assertion) con fuente.
--   * Los nutrientes van en su propia tabla (no como EAV) por volumen.
--
-- CLAVES: se usan enteros autoincrementales como PK fisica (eficiencia y tamano
-- para millones de filas). IMPORTANTE: estos ids se RENUMERAN en cada rebuild de
-- la BD. La API y la app deben buscar SIEMPRE por codigo de barras y NUNCA
-- guardar product_id entre versiones de la base.
--
-- Portabilidad a PostgreSQL: INTEGER PK AUTOINCREMENT -> BIGINT GENERATED AS
-- IDENTITY; TEXT de fechas -> TIMESTAMPTZ/DATE. El resto es estandar.

PRAGMA foreign_keys = ON;

-- --------------------------------------------------------------------------
-- Fuentes y licencias
-- --------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS source (
    source_id            TEXT PRIMARY KEY,   -- p.ej. 'AESAN', 'OFF'
    name                 TEXT NOT NULL,
    homepage             TEXT,
    license_id           TEXT NOT NULL,      -- p.ej. 'CC0-1.0'
    commercial_use       INTEGER NOT NULL,   -- 0/1
    redistribution       TEXT NOT NULL,      -- 'yes' | 'aggregated' | 'no'
    copyleft             INTEGER NOT NULL,   -- 0/1
    attribution_required INTEGER NOT NULL,   -- 0/1
    attribution_text     TEXT,
    last_license_review  TEXT NOT NULL       -- fecha ISO de la ultima revision legal
);

CREATE TABLE IF NOT EXISTS source_policy_history (
    policy_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id      TEXT NOT NULL REFERENCES source(source_id),
    license_id     TEXT NOT NULL,
    policy_version TEXT,
    recorded_at    TEXT NOT NULL,
    notes          TEXT
);

-- --------------------------------------------------------------------------
-- Registro inmutable de cada fila/entidad importada (procedencia por registro de origen)
-- --------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS source_record (
    source_record_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id         TEXT NOT NULL REFERENCES source(source_id),
    source_native_id  TEXT NOT NULL,         -- p.ej. EAN en AESAN, code en OFF
    retrieved_at      TEXT NOT NULL,         -- cuando lo descargamos
    source_version    TEXT,                  -- release del dataset (p.ej. '2026-10-29')
    source_updated_at TEXT,                  -- fecha que la fuente da del registro
    raw_hash          TEXT,                  -- SHA-256 de los valores raw de la fila
    product_id        INTEGER REFERENCES canonical_product(product_id), -- producto al que se fusiono
    is_winner         INTEGER NOT NULL DEFAULT 0, -- 1 si es el registro canonico del producto
    UNIQUE (source_id, source_native_id, source_version)
);

-- --------------------------------------------------------------------------
-- Producto canonico (identidad propia, no la del codigo de barras)
-- --------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS canonical_product (
    product_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    product_type    TEXT NOT NULL,           -- 'food' | 'supplement' | 'drug' | ...
    canonical_name  TEXT,
    name_lang       TEXT,                    -- idioma de canonical_name (ISO-639, p.ej. 'en','es')
    brand           TEXT,
    category        TEXT,
    market_country  TEXT,
    status          TEXT NOT NULL DEFAULT 'active',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

-- --------------------------------------------------------------------------
-- Identificadores (GTIN/EAN/UPC/NDC/...). Varios por producto.
-- --------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS product_identifier (
    identifier_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id       INTEGER NOT NULL REFERENCES canonical_product(product_id),
    scheme           TEXT NOT NULL,           -- 'GTIN-12','GTIN-13','GTIN-14','GTIN-8','GTIN','NDC',...
    raw_value        TEXT NOT NULL,           -- valor tal cual lo da la fuente
    normalized_value TEXT,                    -- GTIN-14 con ceros a la izquierda (si aplica)
    checksum_valid   INTEGER,                 -- 0/1/NULL
    derived          INTEGER NOT NULL DEFAULT 0, -- 1 si lo derivamos (no lo afirma la fuente)
    package_level    TEXT,
    country_scope    TEXT,
    valid_from       TEXT,
    valid_to         TEXT,
    source_record_id INTEGER NOT NULL REFERENCES source_record(source_record_id)
);

-- --------------------------------------------------------------------------
-- Afirmaciones de atributos (nombre, marca, ingredientes, ...)
-- --------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS attribute_assertion (
    assertion_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id            INTEGER NOT NULL REFERENCES canonical_product(product_id),
    field_name            TEXT NOT NULL,      -- 'name','brand','ingredients','serving_size',...
    lang                  TEXT,               -- idioma del valor (ISO-639); prepara multiidioma
    normalized_value      TEXT,
    raw_value             TEXT,
    source_record_id      INTEGER NOT NULL REFERENCES source_record(source_record_id),
    confidence            REAL,
    effective_from        TEXT,
    effective_to          TEXT,
    selected_as_canonical INTEGER NOT NULL DEFAULT 0
);

-- --------------------------------------------------------------------------
-- Nutrientes (tabla propia por volumen; NO como attribute_assertion)
-- --------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS product_nutrient (
    product_nutrient_id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id          INTEGER NOT NULL REFERENCES canonical_product(product_id),
    nutrient_code       TEXT NOT NULL,        -- codigo interno (ver etl/nutrients.py)
    nutrient_name       TEXT,
    amount              REAL,
    unit                TEXT,
    basis               TEXT,                 -- 'per_100g_or_ml' (AESAN y OFF; Reglamento UE 1169/2011)
    source_record_id    INTEGER NOT NULL REFERENCES source_record(source_record_id)
);

-- --------------------------------------------------------------------------
-- Imagenes / assets (cada uno con su propia licencia)
-- --------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS product_asset (
    asset_id               INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id             INTEGER NOT NULL REFERENCES canonical_product(product_id),
    source_record_id       INTEGER REFERENCES source_record(source_record_id),
    asset_url              TEXT,
    asset_type             TEXT,
    copyright_holder       TEXT,
    license                TEXT,
    redistribution_allowed INTEGER,
    commercial_use_allowed INTEGER,
    expires_at             TEXT
);
