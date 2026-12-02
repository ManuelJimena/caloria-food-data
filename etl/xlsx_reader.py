"""Lector minimo de .xlsx con biblioteca estandar (zipfile + xml.etree).

Pensado para datasets tabulares (texto y numeros), no para formato/formulas.
Precauciones (ver revision del ETL):
  * Las celdas vacias se OMITEN en el XML: se mapea cada celda por su letra de
    columna (atributo r="C12"), nunca por posicion.
  * Se manejan los tipos: t="s" (indice a sharedStrings), t="inlineStr", t="str"
    (cadena de formula) y numerico (sin t o t="n").
  * Los numeros se devuelven como str tal cual aparecen en <v> (sin pasar por
    float), para que el llamante pueda usar Decimal en codigos EAN.
"""
from __future__ import annotations

import re
import zipfile
from xml.etree import ElementTree as ET

_COL_RE = re.compile(r"^([A-Z]+)")


def _local(tag: str) -> str:
    return tag.split("}")[-1]


def _col_to_idx(cell_ref: str) -> int:
    letters = _COL_RE.match(cell_ref).group(1)
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - ord("A") + 1)
    return n - 1  # 0-based


def _load_shared_strings(zf: zipfile.ZipFile) -> list[str]:
    try:
        data = zf.read("xl/sharedStrings.xml")
    except KeyError:
        return []
    strings = []
    for _, el in ET.iterparse(_bytes_io(data)):
        if _local(el.tag) == "si":
            # concatenar todos los <t> dentro del <si> (puede haber varios runs)
            text = "".join(t.text or "" for t in el.iter() if _local(t.tag) == "t")
            strings.append(text)
            el.clear()
    return strings


def _bytes_io(data: bytes):
    import io
    return io.BytesIO(data)


def _sheet_path(zf: zipfile.ZipFile, sheet_index: int) -> str:
    # workbook.xml lista las hojas en orden; sus r:id se resuelven en los rels.
    wb = ET.fromstring(zf.read("xl/workbook.xml"))
    rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
    rid_to_target = {}
    for rel in rels:
        rid_to_target[rel.get("Id")] = rel.get("Target")
    sheets = [el for el in wb.iter() if _local(el.tag) == "sheet"]
    sheet = sheets[sheet_index]
    rid = None
    for k, v in sheet.attrib.items():
        if _local(k) == "id":
            rid = v
    target = rid_to_target[rid]
    if not target.startswith("xl/"):
        target = "xl/" + target.lstrip("/")
    return target


def sheet_names(path: str) -> list[str]:
    with zipfile.ZipFile(path) as zf:
        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        return [el.get("name") for el in wb.iter() if _local(el.tag) == "sheet"]


def iter_rows(path: str, sheet_index: int = 0):
    """Genera cada fila como lista de celdas (str o None), alineadas por columna."""
    with zipfile.ZipFile(path) as zf:
        shared = _load_shared_strings(zf)
        sheet_path = _sheet_path(zf, sheet_index)
        data = zf.read(sheet_path)
    for _, row_el in _iter_row_elements(data):
        cells = {}
        maxcol = -1
        for c in row_el:
            if _local(c.tag) != "c":
                continue
            ref = c.get("r") or ""
            idx = _col_to_idx(ref) if ref else (maxcol + 1)
            t = c.get("t")
            val = None
            if t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter() if _local(x.tag) == "t")
            else:
                v = None
                for ch in c:
                    if _local(ch.tag) == "v":
                        v = ch.text
                        break
                if v is not None:
                    if t == "s":
                        val = shared[int(v)]
                    else:
                        val = v  # numerico o cadena de formula: tal cual
            cells[idx] = val
            if idx > maxcol:
                maxcol = idx
        row = [cells.get(i) for i in range(maxcol + 1)]
        row_el.clear()
        yield row


def _iter_row_elements(data: bytes):
    for ev, el in ET.iterparse(_bytes_io(data)):
        if _local(el.tag) == "row":
            yield ev, el
