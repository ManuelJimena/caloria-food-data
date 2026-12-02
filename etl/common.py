"""Utilidades compartidas del ETL: rutas, hashing, UUID, conexion SQLite y manifiesto.

Pensado para ejecutarse bajo `python -I`. Como `-I` no antepone el directorio
del script a sys.path, cada script de entrada hace:

    import os, sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

antes de importar este modulo. El directorio insertado es etl/ (codigo propio,
de confianza), nunca el directorio de datos descargados.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone

ETL_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(ETL_DIR)
DB_DIR = os.path.join(PROJECT_DIR, "db")
DATA_DIR = os.path.join(PROJECT_DIR, "data")
DEFAULT_DB = os.path.join(DB_DIR, "products.db")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_uuid() -> str:
    return str(uuid.uuid4())


def sha256_file(path: str, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_manifest_field(manifest_path: str, field: str, default=None):
    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            return json.load(f).get(field, default)
    except OSError:
        return default


def write_manifest(path: str, data: dict) -> None:
    data = dict(data)
    data.setdefault("written_at", now_iso())
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def connect(db_path: str, build_mode: bool = False) -> sqlite3.Connection:
    """Abre la BD. En build_mode desactiva journal/sync para carga masiva."""
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON;")
    if build_mode:
        conn.execute("PRAGMA journal_mode = OFF;")
        conn.execute("PRAGMA synchronous = OFF;")
        conn.execute("PRAGMA temp_store = MEMORY;")
    return conn


def apply_schema(conn: sqlite3.Connection, schema_path: str | None = None) -> None:
    schema_path = schema_path or os.path.join(ETL_DIR, "schema.sql")
    with open(schema_path, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    conn.commit()


def connect_ro(path: str) -> sqlite3.Connection:
    """Abre una BD existente en SOLO LECTURA (no crea un fichero vacio si la ruta es erronea)."""
    import pathlib
    if not os.path.isfile(path):
        raise SystemExit(f"ABORTADO: no existe la BD {path}")
    return sqlite3.connect(pathlib.Path(path).resolve().as_uri() + "?mode=ro", uri=True)


def apply_indexes(conn: sqlite3.Connection, indexes_path: str | None = None) -> None:
    indexes_path = indexes_path or os.path.join(ETL_DIR, "indexes.sql")
    with open(indexes_path, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    conn.commit()


# Catalogo de fuentes con su licencia (ver data/deep-research-report.md).
SOURCES = {
    "DSLD": {
        "name": "NIH Dietary Supplement Label Database",
        "homepage": "https://dsld.od.nih.gov/",
        "license_id": "CC0-1.0",
        "commercial_use": 1,
        "redistribution": "yes",
        "copyleft": 0,
        "attribution_required": 0,
        "attribution_text": "Data from NIH DSLD (public domain, CC0).",
    },
    "AESAN": {
        "name": "AESAN - Base de datos de alimentos y bebidas comercializados en Espana (2022)",
        "homepage": "https://aesan.gob.es/datos-abiertos/alimentos-y-bebidas",
        "license_id": "AESAN-aviso-legal",
        "commercial_use": 1,
        "redistribution": "yes",
        "copyleft": 0,
        "attribution_required": 1,
        "attribution_text": ("Fuente: AESAN - Base de datos de alimentos y bebidas "
                             "comercializados en Espana (datos de 2022). Ultima "
                             "actualizacion del conjunto: 2025-07-29. "
                             "https://aesan.gob.es/datos-abiertos/alimentos-y-bebidas"),
    },
    "OFF": {
        "name": "Open Food Facts",
        "homepage": "https://world.openfoodfacts.org/",
        "license_id": "ODbL-1.0",
        "commercial_use": 1,
        "redistribution": "share-alike",
        "copyleft": 1,
        "attribution_required": 1,
        "attribution_text": ("Contains data from Open Food Facts, available under "
                             "the Open Database License (ODbL)."),
    },
}


def register_source(conn: sqlite3.Connection, source_id: str,
                    last_license_review: str, policy_version: str | None = None,
                    name: str | None = None, attribution_text: str | None = None) -> None:
    """name y attribution_text sustituyen a los de SOURCES (p. ej. los del manifest de
    la release cargada, para que la atribucion tenga su ano y su fecha reales)."""
    s = dict(SOURCES[source_id])
    if name:
        s["name"] = name
    if attribution_text:
        s["attribution_text"] = attribution_text
    conn.execute(
        """INSERT OR REPLACE INTO source
           (source_id, name, homepage, license_id, commercial_use, redistribution,
            copyleft, attribution_required, attribution_text, last_license_review)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (source_id, s["name"], s["homepage"], s["license_id"], s["commercial_use"],
         s["redistribution"], s["copyleft"], s["attribution_required"],
         s["attribution_text"], last_license_review),
    )
    conn.execute(
        """INSERT INTO source_policy_history
           (source_id, license_id, policy_version, recorded_at, notes)
           VALUES (?,?,?,?,?)""",
        (source_id, s["license_id"], policy_version, now_iso(),
         "Registro automatico en la ingestion."),
    )
    conn.commit()
