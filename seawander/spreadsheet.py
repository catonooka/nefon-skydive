"""Zero-dependency spreadsheet & table reader/writer (`.xlsx`, `.csv`, `.tsv`, `.json`) for SeaWander.

Uses Python standard library only (`zipfile`, `xml.etree.ElementTree`, `csv`, `json`) so Excel
`.xlsx` data-entry workflows work out-of-the-box on any Linux or macOS machine without requiring
`openpyxl`, `pandas`, or LibreOffice — with full UTF-8 / Vietnamese diacritic fidelity.
"""

from __future__ import annotations

import csv
import datetime as _dt
import json
import re
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as _xml_escape

_CELL_COL_RE = re.compile(r"^([A-Za-z]+)")


def _col_letters_to_idx(letters: str) -> int:
    idx = 0
    for ch in letters.upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _idx_to_col_letters(idx: int) -> str:
    n = idx + 1
    chars: list[str] = []
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(ord("A") + rem))
    return "".join(reversed(chars))


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _read_xlsx_matrix(path: Path, sheet: str | int | None = None) -> tuple[str, list[list[str]]]:
    with zipfile.ZipFile(path, "r") as zf:
        names = set(zf.namelist())

        # 1. Shared strings table (xl/sharedStrings.xml)
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in names:
            sst_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in sst_root:
                if _strip_ns(si.tag) != "si":
                    continue
                parts: list[str] = []
                for elem in si.iter():
                    if _strip_ns(elem.tag) == "t" and elem.text:
                        parts.append(elem.text)
                shared_strings.append("".join(parts))

        # 2. Workbook sheets -> target worksheet XML path
        sheet_entries: list[tuple[str, str]] = []  # (name, target_zip_path)
        if "xl/workbook.xml" in names:
            wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
            rels_map: dict[str, str] = {}
            if "xl/_rels/workbook.xml.rels" in names:
                rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
                for rel in rels_root:
                    rid = rel.attrib.get("Id") or ""
                    tgt = rel.attrib.get("Target") or ""
                    if rid and tgt:
                        tgt = tgt.lstrip("/")
                        if not tgt.startswith("xl/"):
                            tgt = "xl/" + tgt
                        rels_map[rid] = tgt
            for sh in wb_root.iter():
                if _strip_ns(sh.tag) != "sheet":
                    continue
                sname = sh.attrib.get("name") or "Sheet1"
                rid = ""
                for k, v in sh.attrib.items():
                    if k.endswith("}id") or k == "r:id" or k == "id":
                        rid = v
                        break
                target = rels_map.get(rid, "")
                if target and target in names:
                    sheet_entries.append((sname, target))

        if not sheet_entries:
            # Fallback: find first xl/worksheets/sheet*.xml
            ws_paths = sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            if not ws_paths:
                raise ValueError(f"No worksheet XML found inside {path}")
            sheet_entries = [("Sheet1", ws_paths[0])]

        chosen_name, chosen_path = sheet_entries[0]
        if isinstance(sheet, int) and 0 <= sheet < len(sheet_entries):
            chosen_name, chosen_path = sheet_entries[sheet]
        elif isinstance(sheet, str) and sheet.strip():
            want = sheet.strip().lower()
            for sn, sp in sheet_entries:
                if sn.lower() == want:
                    chosen_name, chosen_path = sn, sp
                    break

        # 3. Parse cells from chosen worksheet XML
        ws_root = ET.fromstring(zf.read(chosen_path))
        matrix: list[list[str]] = []
        for row_el in ws_root.iter():
            if _strip_ns(row_el.tag) != "row":
                continue
            row_cells: dict[int, str] = {}
            max_col = -1
            auto_col = 0
            for c_el in row_el:
                if _strip_ns(c_el.tag) != "c":
                    continue
                ref = c_el.attrib.get("r") or ""
                m = _CELL_COL_RE.match(ref)
                cidx = _col_letters_to_idx(m.group(1)) if m else auto_col
                auto_col = cidx + 1
                ctype = c_el.attrib.get("t") or ""

                val = ""
                if ctype == "inlineStr":
                    parts = [e.text for e in c_el.iter() if _strip_ns(e.tag) == "t" and e.text]
                    val = "".join(parts)
                else:
                    v_text = ""
                    for child in c_el:
                        if _strip_ns(child.tag) == "v" and child.text is not None:
                            v_text = child.text
                            break
                    if ctype == "s":
                        try:
                            val = shared_strings[int(v_text)]
                        except Exception:
                            val = v_text
                    elif ctype == "b":
                        val = "TRUE" if v_text == "1" else "FALSE"
                    else:
                        # Clean trailing ".0" on integer-valued numeric cells if exact
                        if v_text and ctype in ("", "n"):
                            try:
                                fv = float(v_text)
                                if fv.is_integer() and "e" not in v_text.lower() and abs(fv) < 1e15:
                                    val = str(int(fv))
                                else:
                                    val = v_text
                            except Exception:
                                val = v_text
                        else:
                            val = v_text
                row_cells[cidx] = val.strip()
                if cidx > max_col:
                    max_col = cidx
            if max_col >= 0:
                dense = [row_cells.get(i, "") for i in range(max_col + 1)]
                if any(cell != "" for cell in dense):
                    matrix.append(dense)
        return chosen_name, matrix


def load_spreadsheet_rows(
    file_path: str | Path,
    *,
    sheet: str | int | None = None,
    max_rows: int = 100,
) -> tuple[list[str], list[dict[str, str]], dict[str, Any]]:
    """Read `.xlsx`, `.csv`, `.tsv`, or `.json` into `(headers, rows, meta)` with zero external deps."""
    p = Path(file_path).expanduser().resolve()
    if not p.exists():
        raise FileNotFoundError(f"Data file not found: {p}")

    ext = p.suffix.lower()
    sheet_name = ""
    if ext == ".xlsx":
        sheet_name, matrix = _read_xlsx_matrix(p, sheet=sheet)
        if not matrix:
            return [], [], {"path": str(p), "format": "xlsx", "sheet": sheet_name, "total_rows": 0}
        headers = [h or f"col_{i + 1}" for i, h in enumerate(matrix[0])]
        raw_rows = matrix[1:]
        rows: list[dict[str, str]] = []
        for r in raw_rows[:max_rows]:
            rec = {headers[i]: (r[i] if i < len(r) else "") for i in range(len(headers))}
            if any(v != "" for v in rec.values()):
                rows.append(rec)
        return headers, rows, {
            "path": str(p),
            "format": "xlsx",
            "sheet": sheet_name,
            "total_rows": len(raw_rows),
            "truncated": len(raw_rows) > max_rows,
        }

    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        with p.open("r", encoding="utf-8-sig", newline="") as f:
            reader = list(csv.reader(f, delimiter=delim))
        if not reader:
            return [], [], {"path": str(p), "format": ext.lstrip("."), "total_rows": 0}
        headers = [h.strip() or f"col_{i + 1}" for i, h in enumerate(reader[0])]
        raw_rows = [r for r in reader[1:] if any(c.strip() for c in r)]
        rows = []
        for r in raw_rows[:max_rows]:
            rows.append({headers[i]: (r[i].strip() if i < len(r) else "") for i in range(len(headers))})
        return headers, rows, {
            "path": str(p),
            "format": ext.lstrip("."),
            "total_rows": len(raw_rows),
            "truncated": len(raw_rows) > max_rows,
        }

    if ext == ".json":
        obj = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(obj, dict):
            # Pick first list value if wrapped (e.g. {"rows": [...]})
            for v in obj.values():
                if isinstance(v, list):
                    obj = v
                    break
        if not isinstance(obj, list):
            raise ValueError(f"JSON data file must contain a list of records: {p}")
        headers = []
        rows = []
        for item in obj[:max_rows]:
            if isinstance(item, dict):
                for k in item.keys():
                    if str(k) not in headers:
                        headers.append(str(k))
                rows.append({str(k): "" if v is None else str(v) for k, v in item.items()})
        return headers, rows, {
            "path": str(p),
            "format": "json",
            "total_rows": len(obj),
            "truncated": len(obj) > max_rows,
        }

    raise ValueError(f"Unsupported spreadsheet/data format '{ext}' (supported: .xlsx, .csv, .tsv, .json)")


def format_spreadsheet_for_goal(
    file_path: str | Path,
    *,
    sheet: str | int | None = None,
    max_rows: int = 100,
) -> tuple[str, int, dict[str, Any]]:
    """Format a spreadsheet as a crisp numbered table block for injection into SeaWander's goal."""
    headers, rows, meta = load_spreadsheet_rows(file_path, sheet=sheet, max_rows=max_rows)
    fname = Path(file_path).name
    sheet_lbl = f", sheet='{meta['sheet']}'" if meta.get("sheet") else ""
    lines = [
        f"DATA SOURCE FILE: {fname} ({meta['format']}{sheet_lbl}, {len(rows)} rows loaded / {meta['total_rows']} total)",
        "COLUMNS: " + " | ".join(headers),
        "ROWS TO PROCESS (process EVERY SINGLE ROW accurately, 1 row per form submission):",
    ]
    for idx, rec in enumerate(rows, start=1):
        kv = " ; ".join(f"{h}={rec.get(h, '')}" for h in headers)
        lines.append(f"  Row {idx}/{len(rows)}: {kv}")
    if meta.get("truncated"):
        lines.append(f"  [Note: truncated to first {len(rows)} of {meta['total_rows']} rows]")
    return "\n".join(lines), len(rows), meta


def write_xlsx(
    path: str | Path,
    headers: list[str],
    rows: list[list[Any]],
    sheet_name: str = "Sheet1",
) -> Path:
    """Create a standards-compliant `.xlsx` workbook using only Python stdlib (readable by Excel/LibreOffice/openpyxl)."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    all_rows = [list(headers)] + [list(r) for r in rows]

    # Build shared strings table for clean compatibility with Excel / LibreOffice / openpyxl
    sst: list[str] = []
    sst_idx: dict[str, int] = {}

    def _intern(s: str) -> int:
        if s not in sst_idx:
            sst_idx[s] = len(sst)
            sst.append(s)
        return sst_idx[s]

    row_xml_parts: list[str] = []
    for r_i, row in enumerate(all_rows, start=1):
        cell_xml: list[str] = []
        for c_i, val in enumerate(row):
            ref = f"{_idx_to_col_letters(c_i)}{r_i}"
            if val is None or val == "":
                continue
            if isinstance(val, bool):
                cell_xml.append(f'<c r="{ref}" t="b"><v>{1 if val else 0}</v></c>')
            elif isinstance(val, (int, float)):
                cell_xml.append(f'<c r="{ref}"><v>{val}</v></c>')
            else:
                si = _intern(str(val))
                cell_xml.append(f'<c r="{ref}" t="s"><v>{si}</v></c>')
        row_xml_parts.append(f'<row r="{r_i}">{"".join(cell_xml)}</row>')

    sst_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        f'count="{len(sst)}" uniqueCount="{len(sst)}">'
        + "".join(f"<si><t>{_xml_escape(s)}</t></si>" for s in sst)
        + "</sst>"
    )
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(row_xml_parts)}</sheetData>'
        "</worksheet>"
    )
    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{_xml_escape(sheet_name)}" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
        "</Relationships>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
        "</Types>"
    )
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
        zf.writestr("xl/sharedStrings.xml", sst_xml)
    return out_path
