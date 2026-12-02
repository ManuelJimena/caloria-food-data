# CalorIA food databases: derivation method

This repository documents and reproduces how the per-country food databases used by the
CalorIA Android app are built. Those databases are **derived from Open Food Facts only** and
are distributed under the **Open Database License (ODbL) 1.0**; this repository is the offer of the derivation method
required by section 4.6 of the ODbL. The databases themselves are published, unrestricted
and free of charge, in the **Releases** of this repository (see "Download").

> Contains data from Open Food Facts, available under the Open Database License (ODbL).
> https://world.openfoodfacts.org — licence: https://opendatacommons.org/licenses/odbl/1-0/

## Sources and versions

| Source | Version | Licence / terms | Manifest |
|---|---|---|---|
| Open Food Facts, full CSV dump | `Last-Modified` 2026-11-30 (downloaded 2026-12-01), SHA-256 in the manifest | ODbL 1.0 (database), DbCL (contents). Images are not used | `manifests/off-2026-11-30.json` |
| AESAN, "Base de datos de alimentos y bebidas comercializados en España" | Data from 2022, last update 2025-07-29, SHA-256 in the manifest | AESAN legal notice: reuse allowed citing the source and the date, without distorting the data | `manifests/aesan-2022.json` |

**Since 2026-12-02 the Open Food Facts databases are not grouped with any other source**
(at Open Food Facts' request). The AESAN data for Spain is a **separate national database**
(`caloria_nat_es.db`) that ships inside the app under the AESAN legal notice; it is **not**
part of the ODbL databases and is not published in the Releases. Earlier releases
(`bases-2026-11-30`) merged AESAN into the Spain database and are superseded.

AESAN attribution: *Fuente: AESAN – Base de datos de alimentos y bebidas comercializados en
España (datos de 2022). Última actualización del conjunto: 2025-07-29.
https://aesan.gob.es/datos-abiertos/alimentos-y-bebidas*

The raw downloads are not included (about 1.5 GB). The OFF URL always serves the **latest**
dump, so the 30 Nov 2026 dump will not be available there later: to obtain exactly the
distributed databases, download them from the Releases (they are the reference). The method
below reproduces them byte for byte from the same inputs (checked on 2026-12-02; only the
`clean_date` value in `meta` changes with the day it runs).

## Download

Release `bases-2026-11-30-v3`: one `caloria_food_<iso>.db.gz` per country (39 countries, SQLite,
gzip, Open Food Facts data only), `SHA256SUMS` and the cleaning report. Licence: ODbL 1.0. Each database carries its
licence, attribution and versions in the `meta` table.

## Layout expected by the ETL

The ETL takes the parent folder of `etl/` as its project folder (`etl/common.py`):

```
<project>/
  etl/                                   # this folder
  data/raw/off/2026-11-30/               # en.openfoodfacts.org.products.csv.gz + manifest.json
  data/raw/aesan/2022/                   # BasedatosWeb.xlsx + manifest.json
  db/                                    # outputs (caloria_food.db, food_off_<iso>.db, ...)
```

Copy `manifests/off-2026-11-30.json` and `manifests/aesan-2022.json` as `manifest.json` into
those folders. Run the ETL from `etl/` (see `etl/REGENERAR.md`); without `--apply`, its outputs
stay in `db/_rebuild/`: pass that folder to `componer_bases.py --etl-db`.

## Method (three steps)

1. **ETL** (`etl/`, procedure in `etl/REGENERAR.md`, Python 3 standard library only):
   - `fetch_off.py` downloads the OFF dump; `build_off.py --country <tag>` builds one silo per
     country (39 countries with the most products); `export_caloria.py` exports each silo to a
     flat table `food` (`food_off_<iso>.db`): GTIN-14 codes, text case normalisation, kJ→kcal
     when kcal is missing, carbohydrates according to each country's labelling law, sanity
     limits, FTS5 index and a `meta` table with the ODbL licence.
   - `load_aesan.py` + `export_caloria.py` build the AESAN flat table (`caloria_food.db`).
   - `rebuild.py` runs everything with checks (`check_flat.py`, `compare_flat.py`, tests).
2. **Composition** (`caloria/componer_bases.py`): each country = its OFF flat table, never
   merged with other sources. Sets the country name in Spanish and removes the `usage` note
   ("internal use"), written before the decision to distribute the databases under the ODbL.
   It also writes the separate Spanish national database `caloria_nat_es.db` (AESAN only).
3. **Cleaning** (`caloria/limpiar_bases.py`): no row is deleted. Computes missing kcal from
   macros (Atwater), converts values stored in kJ, marks each row with `quality`
   (`ok`, `corregido`, `dudoso`, `sin_datos`), keeps the original kcal in
   `calories_original`, sets `source` (`OFF`, or `AESAN` in the national database) and writes
   licence, attribution and versions in `meta` (`clean_version` 3). Report:
   `reports/limpieza_2026-12-02.md`.

```
python -I etl/rebuild.py ...                      # see etl/REGENERAR.md
python -I caloria/componer_bases.py --etl-db <etl>/db --salida <dir>
python -I caloria/limpiar_bases.py --entrada <dir> --salida <out> \
    --off-manifest manifests/off-2026-11-30.json \
    --aesan-manifest manifests/aesan-2022.json
```

Note: some ETL comments describe the OFF flat tables as "internal use". They were written
before the decision (2026-12-02) to distribute the databases under the ODbL; the method itself
is unchanged.

## Licences

- **Databases** `caloria_food_<iso>.db` produced by this method: **ODbL 1.0**. Individual contents
  from Open Food Facts: DbCL 1.0.
- **National database** `caloria_nat_es.db` (AESAN only, inside the app): AESAN legal notice
  (cite source and date, do not distort the data, no endorsement implied). Not ODbL.
- **Code** in this repository: MIT (see `LICENSE`).

AESAN data is processed (text case of names and brands, kcal computed from macros or converted
from kJ); the attribution in its database and in the app says so. The app searches AESAN first
and, only when it has no results, the Open Food Facts database.

---

## Resumen en español

Este repositorio documenta y reproduce cómo se generan las bases de alimentos por país de la
app CalorIA. Las bases **derivan solo de Open Food Facts** (volcado del 30/11/2026) y se
distribuyen bajo la **ODbL 1.0**; desde el 02/12/2026 no se agrupan con otras fuentes, a petición
de Open Food Facts. Los datos de **AESAN** (España, datos de 2022) van en una base nacional
aparte (`caloria_nat_es.db`), dentro de la app y con el aviso legal de AESAN, fuera de la ODbL; este repositorio es la oferta del método de obtención que exige su apartado 4.6.
El proceso tiene tres pasos: la ETL (`etl/`), la composición por país sin mezclar fuentes
(`caloria/componer_bases.py`) y la limpieza sin borrar filas
(`caloria/limpiar_bases.py`). Las bases se pueden descargar en las *Releases* del repositorio.
El código está bajo licencia MIT; las bases, bajo la ODbL 1.0.
