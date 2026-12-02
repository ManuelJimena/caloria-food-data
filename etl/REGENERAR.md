> Nota de la publicación (02/12/2026): este fichero es una copia del proyecto original de la ETL. Las
> referencias a `CLAUDE.md`, `TOOLS.md` e `INTEGRACION_CALORIA.md` apuntan a documentos internos que no se
> publican. Los avisos de «uso interno» son anteriores a la decisión de distribuir las bases bajo la ODbL.
> Para reproducir las bases sigue el `README.md` de la raíz.

# REGENERAR.md — Cómo rehacer todas las bases (proceso guardado)

Procedimiento único y probado para regenerar las bases del proyecto. Lo hace
`etl/rebuild.py`: construye todo en `db/_rebuild/`, lo comprueba y solo sustituye
los ficheros de `db/` con `--apply` y si todo da OK. Todos los comandos se
ejecutan desde `etl/`.

## Qué hace (en orden)

| Paso | Qué | Script |
|---|---|---|
| 0 | Comprueba que las descargas existen y que su SHA-256 coincide con su `manifest.json` | `rebuild.py` |
| 1 | Tests unitarios: GTIN, regla de hidratos y normalización de textos | `test_gtin.py`, `test_carbs.py`, `test_text_case.py` |
| 2 | AESAN → `products.db` (+ `verify_db`) → `caloria_food.db` (la app) | `load_aesan.py`, `verify_db.py`, `export_caloria.py` |
| 3 | **Separa OFF por país**: un silo `off_<iso>.db` por cada uno de los 39 países (+ `verify_db`) | `build_off.py --country` |
| 4 | Planos `food_off_<iso>.db`: **hidratos según la ley del país**, **textos normalizados**, FTS5 y `meta` ODbL | `export_caloria.py` (`nutrients.py`, `text_case.py`) |
| 5 | Comprueba cada plano contra su origen, fila a fila: están todas las filas esperadas, `code` = GTIN-14 de `code_raw`, textos (solo caso, regla, `name_norm`), **todos** los nutrientes y la regla de hidratos, `source`, `last_updated`, FTS5, `meta` y un solo país | `check_flat.py` |
| 6 | Juego de referencia `food_off_ref_es.db` y sus tests | `build_reference_es.py`, `test_reference.py` |
| 7 | Compara con lo actual: `caloria_food.db` completo (filas, `rowid`, columnas, búsquedas FTS5) y cada plano OFF por códigos (filas y códigos que desaparecen) | `compare_flat.py` |
| 8 | Con `--apply`: sustitución **atómica**. Comprueba antes que ningún fichero está en uso, mueve **todos** los actuales a `db/_prev/<fecha>/` y coloca los nuevos. Si algo falla, lo revierte todo | `rebuild.py` |

Si un paso falla, el proceso se detiene, escribe `db/_rebuild/REPORT.json` (con el
estado de cada paso) y **no sustituye nada**. Solo puede haber una ejecución a la vez
(bloqueo `db/_rebuild.lock`).

## Caso 1 — Cambió una regla (hidratos, textos, saneado…)

Reutiliza `products.db` y los silos. Tarda unos 2 minutos.

1. Edita la regla y su test (`nutrients.py` + `test_carbs.py`, `text_case.py` + `test_text_case.py`…).
2. Prueba sin sustituir nada:
   `python -I rebuild.py --skip-aesan --skip-silos`
3. Lee el resultado. Si `caloria_food.db` cambia, revisa `db/_rebuild/compare_caloria_food.json`.
4. Sustituye:
   `python -I rebuild.py --skip-aesan --skip-silos --apply`
   (añade `--accept-app-changes` si el cambio en `caloria_food.db` es el esperado).
5. Actualiza `CLAUDE.md`, `TOOLS.md` e `INTEGRACION_CALORIA.md` si la regla cambia lo que ve la app.

## Caso 2 — Volcado nuevo de Open Food Facts

Tiempo **estimado** (no medido con los 39): 30–45 minutos con 4 procesos. Medido: un
silo lee el volcado completo en unos 2 minutos (Luxemburgo, 107 s).

1. Consulta si hay volcado nuevo: `python -I fetch_off.py --dry-run`
2. Descárgalo (≈1,5 GB, gratis): `python -I fetch_off.py` → `data/raw/off/<fecha>/` con `manifest.json`.
3. Prueba: `python -I rebuild.py --skip-aesan --off-release <fecha>`
4. Revisa `off_codigos_que_desaparecen` en `REPORT.json`: con un volcado nuevo es normal
   que OFF retire algunos productos.
5. Sustituye: `python -I rebuild.py --skip-aesan --off-release <fecha> --apply`
   (añade `--accept-off-changes` si algún plano pierde códigos y lo has revisado).

## Caso 3 — Versión nueva de AESAN

1. Descarga el Excel desde https://aesan.gob.es/datos-abiertos/alimentos-y-bebidas en
   `data/raw/aesan/<año>/` y crea su `manifest.json`. Copia el de 2022 y actualiza
   `release`, `url`, `sha256`, `size_bytes`, `last_updated`, `retrieved_at`,
   `dataset` y **`attribution_text`** (año de los datos y fecha de actualización).
   La carpeta `<año>` es la release: `products.db` la guarda y `caloria_food.db` toma
   `last_updated` de su manifest. Si faltan estos campos, el proceso se detiene.
2. Re-perfila antes de confiar en el mapeo de columnas: `python -I profile_aesan.py <xlsx>`.
   Si cambian las columnas, ajusta `nutrients.AESAN_COLUMNS`.
3. Prueba: `python -I rebuild.py --aesan-xlsx <xlsx> --skip-silos` (la release sale de la
   carpeta del Excel; también se puede indicar con `--aesan-release <año>`).
4. Revisa `compare_caloria_food.json`: la app **cambiará**.
5. Sustituye: `python -I rebuild.py --aesan-xlsx <xlsx> --skip-silos --apply --accept-app-changes`
6. Actualiza el texto de atribución en `INTEGRACION_CALORIA.md` (sección 6) con el
   `attribution_text` del nuevo manifest. Revisa también `common.SOURCES["AESAN"]`.

## Opciones de `rebuild.py`

| Opción | Efecto |
|---|---|
| `--skip-aesan` | Reutiliza `db/products.db` |
| `--skip-silos` | Reutiliza `db/off_<iso>.db` |
| `--countries es,fr,us` | Solo esos países (por defecto, los 39). Sin `es` no se rehace el juego de referencia |
| `--off-release <fecha>` | Carpeta de `data/raw/off/` (por defecto, la más reciente) |
| `--aesan-xlsx <ruta>` | Excel de AESAN (por defecto, el de 2022) |
| `--aesan-release <año>` | Release de AESAN (por defecto, la carpeta del Excel) |
| `--stage db/_rebuild…` | Carpeta de preparación; debe estar en `db/` y empezar por `_rebuild` |
| `--jobs N` | Procesos en paralelo (por defecto 4) |
| `--apply` | Sustituye los ficheros de `db/` si todo da OK |
| `--accept-app-changes` | Permite sustituir `caloria_food.db` aunque cambie su contenido |
| `--accept-off-changes` | Permite sustituir planos OFF que pierden códigos |

## Avisos

- Cierra cualquier programa que tenga abiertas las bases (DB Browser, Android Studio):
  en Windows la sustitución falla si un fichero está abierto.
- `--apply` sustituye todo lo que se ha construido: `caloria_food.db`, los planos y el
  juego de referencia; además `products.db` sin `--skip-aesan` y los silos sin
  `--skip-silos`. Las versiones anteriores quedan en `db/_prev/<fecha>/` (con
  `REPORT.json`). Con silos nuevos ocupan varios GB.
- Para volver atrás: mueve los ficheros de `db/_prev/<fecha>/` a `db/`.
- `db/_rebuild/` y `db/_prev/` se pueden borrar cuando todo esté bien.
- Si un proceso se cortó y quedó `db/_rebuild.lock`, bórralo antes de repetir.
- Para añadir un país: añádelo a `COUNTRY_ISO` en `build_off.py` y, si su ley de
  etiquetado es conocida, a `LABEL_REGIME_SIN_FIBRA` o `LABEL_REGIME_TOTAL` en
  `nutrients.py` (con su test).

## Probado (2026-12-01, tras la validación)

- `--skip-aesan --skip-silos` con los 39 países: OK en 1,7 min; `caloria_food.db` sin cambios.
- Camino completo (Excel de AESAN + volcado de OFF) con Luxemburgo: OK en 2,1 min; `caloria_food.db` idéntico.
- `--apply`: sustituye, guarda la copia en `db/_prev/` y la app queda con el mismo hash.
- Fallos provocados (plano alterado, descarga inexistente, país desconocido): se detecta y no se sustituye nada.
- En una copia aislada: un export con la mitad de filas y códigos erróneos se detecta;
  un fichero en uso detiene la sustitución antes de tocar nada; un fallo a mitad de la
  sustitución se revierte; un plano que pierde códigos exige `--accept-off-changes`;
  un segundo proceso y `--stage db/_prev` se rechazan.
