r"""Descarga un volcado nuevo de Open Food Facts con su manifest.json.

Uso:  python -I fetch_off.py --dry-run     (solo consulta fecha y tamano; no descarga)
      python -I fetch_off.py               (descarga en data/raw/off/<fecha>/)

  * La fecha (<fecha> = release) sale de la cabecera Last-Modified del servidor.
  * Descarga en un fichero .part, calcula el SHA-256 mientras descarga, comprueba el
    tamano y solo al final lo renombra y escribe manifest.json (mismo formato que el
    del 2026-11-30). Si la carpeta de esa fecha ya existe, no hace nada.
  * Gratuito y sin credenciales. Unos 1,5 GB.
Despues: python -I rebuild.py --off-release <fecha>
"""
from __future__ import annotations

import argparse
import email.utils
import hashlib
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

URL = "https://static.openfoodfacts.org/data/en.openfoodfacts.org.products.csv.gz"
FILE = "en.openfoodfacts.org.products.csv.gz"
UA = {"User-Agent": "bbdd-etl/1.0 (descarga del volcado publico)"}


def head():
    req = urllib.request.Request(URL, method="HEAD", headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        lm = r.headers.get("Last-Modified")
        size = int(r.headers.get("Content-Length") or 0)
    release = email.utils.parsedate_to_datetime(lm).strftime("%Y-%m-%d") if lm else None
    return release, size, lm


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    release, size, lm = head()
    if not release:
        sys.exit("ABORTADO: el servidor no da Last-Modified; no se puede fechar el volcado.")
    folder = os.path.join(common.DATA_DIR, "raw", "off", release)
    print(f"Volcado del servidor: {release} ({size / 1048576:.0f} MB) -> {folder}")
    if os.path.exists(os.path.join(folder, "manifest.json")):
        print("Ya descargado (existe manifest.json). Nada que hacer.")
        return
    if args.dry_run:
        print("--dry-run: no se descarga.")
        return
    os.makedirs(folder, exist_ok=True)
    dest = os.path.join(folder, FILE)
    part = dest + ".part"
    h = hashlib.sha256()
    done = 0
    with urllib.request.urlopen(urllib.request.Request(URL, headers=UA), timeout=120) as r, \
            open(part, "wb") as fh:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            fh.write(chunk)
            h.update(chunk)
            done += len(chunk)
            if done % (200 << 20) < (1 << 20):
                print(f"  {done / 1048576:.0f} MB")
    if size and done != size:
        sys.exit(f"ABORTADO: descargados {done} bytes y el servidor anunciaba {size}. "
                 f"Se deja {part} para revisar.")
    os.replace(part, dest)
    common.write_manifest(os.path.join(folder, "manifest.json"), {
        "source": "OFF",
        "dataset": "Open Food Facts - products CSV (full dump)",
        "release": release,
        "url": URL,
        "file": FILE,
        "size_bytes": done,
        "size_mb": round(done / 1048576, 2),
        "sha256": h.hexdigest().upper(),
        "retrieved_at": common.now_iso()[:10],
        "format": "CSV, UTF-8, separador tabulador, gzip",
        "license": "ODbL-1.0",
        "license_note": "Base bajo ODbL; contenidos DbCL; imagenes CC BY-SA (no se cargan). "
                        "Atribucion obligatoria. Los silos off_<iso>.db son bases derivadas ODbL.",
        "source_page": "https://world.openfoodfacts.org/data",
        "remote_last_modified": lm,
    })
    print(f"OK: {dest}\nSiguiente paso: python -I rebuild.py --off-release {release}")


if __name__ == "__main__":
    main()
