"""Built-in zero-dependency Office & document processing MCP server.

Reads and creates Word (.docx), Excel (.xlsx), PowerPoint (.pptx), and CSV files using
Python's standard library (zipfile + ElementTree + csv) so it works even on Windows PCs
without Microsoft Office installed, plus optional Windows COM conversion to PDF.
"""
from __future__ import annotations

import csv
import json
import os
from pathlib import Path
import re
from typing import Any, BinaryIO
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as xml_escape
import zipfile

from freehand.plus import mcp_stdio


class OfficeError(Exception):
    """Raised when an Office document operation fails."""


def _json_result(payload: dict[str, Any]) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}]}


def _require_file(raw_path: Any, expected_exts: tuple[str, ...] = ()) -> Path:
    text = str(raw_path or "").strip()
    if not text:
        raise OfficeError("path is required.")
    p = Path(text).expanduser()
    if not p.is_file():
        raise OfficeError(f"File not found: {p}")
    if expected_exts and p.suffix.lower() not in expected_exts:
        raise OfficeError(f"Expected file with extension {', '.join(expected_exts)} (got {p.suffix}).")
    return p


# ---- DOCX (Word) ------------------------------------------------------------------------------------------------- #
_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def docx_read(path: Path, max_chars: int = 80_000) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(path) as zf:
            xml_bytes = zf.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError, OSError) as exc:
        raise OfficeError(f"Could not read DOCX {path}: {exc}") from None

    root = ET.fromstring(xml_bytes)
    body = root.find(f"{{{_W_NS}}}body")
    if body is None:
        return {"path": str(path), "paragraphs": [], "tables": [], "text": ""}

    paragraphs: list[str] = []
    tables: list[list[list[str]]] = []
    chunks: list[str] = []

    def _para_text(p_el: ET.Element) -> str:
        parts = [t.text for t in p_el.iter(f"{{{_W_NS}}}t") if t.text]
        return "".join(parts).strip()

    for child in body:
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            txt = _para_text(child)
            if txt:
                paragraphs.append(txt)
                chunks.append(txt)
        elif tag == "tbl":
            rows: list[list[str]] = []
            for tr in child.findall(f"{{{_W_NS}}}tr"):
                row = []
                for tc in tr.findall(f"{{{_W_NS}}}tc"):
                    cell_txt = " ".join(filter(None, (_para_text(p) for p in tc.findall(f"{{{_W_NS}}}p"))))
                    row.append(cell_txt)
                if row:
                    rows.append(row)
            if rows:
                tables.append(rows)
                chunks.append("\n".join(" | ".join(r) for r in rows))

    full_text = "\n\n".join(chunks)
    return {
        "path": str(path.resolve()),
        "paragraph_count": len(paragraphs),
        "table_count": len(tables),
        "paragraphs": paragraphs[:500],
        "tables": tables[:50],
        "text": full_text[:max_chars],
        "truncated": len(full_text) > max_chars,
    }


def docx_write(
    path: Path,
    *,
    title: str = "",
    paragraphs: list[str] | None = None,
    tables: list[list[list[str]]] | None = None,
) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    body_xml: list[str] = []

    def _p_xml(text: str, *, bold: bool = False, size_half_pt: int | None = None) -> str:
        rpr = ""
        if bold or size_half_pt:
            inner = ("<w:b/>" if bold else "") + (f'<w:sz w:val="{size_half_pt}"/>' if size_half_pt else "")
            rpr = f"<w:rPr>{inner}</w:rPr>"
        return f'<w:p><w:r>{rpr}<w:t xml:space="preserve">{xml_escape(text)}</w:t></w:r></w:p>'

    if title.strip():
        body_xml.append(_p_xml(title.strip(), bold=True, size_half_pt=32))
    for para in paragraphs or []:
        text = str(para)
        if text.startswith("### "):
            body_xml.append(_p_xml(text[4:], bold=True, size_half_pt=24))
        elif text.startswith("## "):
            body_xml.append(_p_xml(text[3:], bold=True, size_half_pt=28))
        elif text.startswith("# "):
            body_xml.append(_p_xml(text[2:], bold=True, size_half_pt=32))
        else:
            body_xml.append(_p_xml(text))
    for tbl in tables or []:
        rows_xml = []
        for r_idx, row in enumerate(tbl):
            cells = "".join(
                f"<w:tc>{_p_xml(str(cell), bold=(r_idx == 0))}</w:tc>" for cell in row
            )
            rows_xml.append(f"<w:tr>{cells}</w:tr>")
        body_xml.append(f"<w:tbl>{''.join(rows_xml)}</w:tbl>")

    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{_W_NS}"><w:body>{"".join(body_xml)}<w:sectPr/></w:body></w:document>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", doc_xml)
    return {"ok": True, "path": str(path.resolve()), "bytes": path.stat().st_size}


# ---- XLSX (Excel) ------------------------------------------------------------------------------------------------ #
_X_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_COL_RE = re.compile(r"^([A-Za-z]+)")


def _col_to_index(ref: str) -> int:
    m = _COL_RE.match(ref)
    if not m:
        return 0
    idx = 0
    for ch in m.group(1).upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _index_to_col(idx: int) -> str:
    out = []
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out.append(chr(ord("A") + rem))
    return "".join(reversed(out))


def xlsx_read(path: Path, sheet: str = "", max_rows: int = 200) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(path) as zf:
            shared: list[str] = []
            if "xl/sharedStrings.xml" in zf.namelist():
                sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in sroot.findall(f"{{{_X_NS}}}si"):
                    shared.append("".join(t.text or "" for t in si.iter(f"{{{_X_NS}}}t")))

            wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
            rels_map: dict[str, str] = {}
            if "xl/_rels/workbook.xml.rels" in zf.namelist():
                rroot = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
                for rel in rroot:
                    rid = rel.attrib.get("Id")
                    tgt = rel.attrib.get("Target", "")
                    if rid and tgt:
                        rels_map[rid] = tgt.lstrip("/")

            sheets_meta: list[tuple[str, str]] = []
            for idx, sh in enumerate(wb_root.findall(f".//{{{_X_NS}}}sheet"), 1):
                sname = sh.attrib.get("name", f"Sheet{idx}")
                rid = sh.attrib.get(f"{{{_R_NS}}}id", "")
                target = rels_map.get(rid, f"worksheets/sheet{idx}.xml")
                if not target.startswith("xl/"):
                    target = f"xl/{target}"
                sheets_meta.append((sname, target))

            if not sheets_meta:
                return {"path": str(path.resolve()), "sheets": [], "sheet": "", "rows": []}

            selected = sheets_meta[0]
            if sheet:
                match = next((s for s in sheets_meta if s[0].lower() == sheet.lower()), None)
                if match is None:
                    raise OfficeError(f"Sheet {sheet!r} not found. Available: {[s[0] for s in sheets_meta]}")
                selected = match

            sxml = ET.fromstring(zf.read(selected[1]))
            rows_out: list[list[Any]] = []
            total_rows = 0
            for row_el in sxml.findall(f".//{{{_X_NS}}}sheetData/{{{_X_NS}}}row"):
                total_rows += 1
                if len(rows_out) >= max_rows:
                    continue
                cells_map: dict[int, Any] = {}
                max_col = -1
                for c in row_el.findall(f"{{{_X_NS}}}c"):
                    ref = c.attrib.get("r", "")
                    cidx = _col_to_index(ref) if ref else (max_col + 1)
                    max_col = max(max_col, cidx)
                    ctype = c.attrib.get("t", "")
                    val: Any = ""
                    if ctype == "inlineStr":
                        val = "".join(t.text or "" for t in c.iter(f"{{{_X_NS}}}t"))
                    else:
                        v_el = c.find(f"{{{_X_NS}}}v")
                        raw_v = v_el.text if v_el is not None and v_el.text is not None else ""
                        if ctype == "s" and raw_v.isdigit() and int(raw_v) < len(shared):
                            val = shared[int(raw_v)]
                        elif ctype == "b":
                            val = raw_v == "1"
                        elif raw_v != "":
                            try:
                                num = float(raw_v)
                                val = int(num) if num.is_integer() else num
                            except ValueError:
                                val = raw_v
                    cells_map[cidx] = val
                rows_out.append([cells_map.get(i, "") for i in range(max_col + 1)])
    except OfficeError:
        raise
    except (zipfile.BadZipFile, KeyError, OSError, ET.ParseError) as exc:
        raise OfficeError(f"Could not read XLSX {path}: {exc}") from None

    return {
        "path": str(path.resolve()),
        "sheets": [s[0] for s in sheets_meta],
        "sheet": selected[0],
        "total_rows": total_rows,
        "truncated": total_rows > max_rows,
        "rows": rows_out,
    }


def xlsx_write(path: Path, sheets: dict[str, list[list[Any]]]) -> dict[str, Any]:
    if not sheets:
        raise OfficeError("Provide at least one sheet with rows.")
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet_entries = list(sheets.items())

    ct_overrides = []
    wb_sheets = []
    wb_rels = []
    sheet_xmls: list[tuple[str, str]] = []

    for idx, (name, rows) in enumerate(sheet_entries, 1):
        safe_name = re.sub(r"[:\\/?*\[\]]", "_", str(name))[:31] or f"Sheet{idx}"
        ct_overrides.append(
            f'<Override PartName="/xl/worksheets/sheet{idx}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
        wb_sheets.append(f'<sheet name="{xml_escape(safe_name)}" sheetId="{idx}" r:id="rId{idx}"/>')
        wb_rels.append(
            f'<Relationship Id="rId{idx}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{idx}.xml"/>'
        )
        row_parts = []
        for r_idx, row in enumerate(rows, 1):
            cell_parts = []
            for c_idx, val in enumerate(row):
                ref = f"{_index_to_col(c_idx)}{r_idx}"
                if isinstance(val, bool):
                    cell_parts.append(f'<c r="{ref}" t="b"><v>{1 if val else 0}</v></c>')
                elif isinstance(val, (int, float)):
                    cell_parts.append(f'<c r="{ref}"><v>{val}</v></c>')
                elif val is not None:
                    cell_parts.append(
                        f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{xml_escape(str(val))}</t></is></c>'
                    )
            row_parts.append(f'<row r="{r_idx}">{"".join(cell_parts)}</row>')
        sxml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<worksheet xmlns="{_X_NS}"><sheetData>{"".join(row_parts)}</sheetData></worksheet>'
        )
        sheet_xmls.append((f"xl/worksheets/sheet{idx}.xml", sxml))

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        + "".join(ct_overrides) + "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<workbook xmlns="{_X_NS}" xmlns:r="{_R_NS}"><sheets>{"".join(wb_sheets)}</sheets></workbook>'
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(wb_rels) + "</Relationships>"
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        for member, content in sheet_xmls:
            zf.writestr(member, content)
    return {"ok": True, "path": str(path.resolve()), "sheets": list(sheets.keys()), "bytes": path.stat().st_size}


# ---- PPTX (PowerPoint) ------------------------------------------------------------------------------------------- #
_A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"


def pptx_read(path: Path) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(path) as zf:
            slide_names = sorted(
                (n for n in zf.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                key=lambda s: int(re.search(r"(\d+)", s).group(1)),  # type: ignore[union-attr]
            )
            slides = []
            for idx, sname in enumerate(slide_names, 1):
                root = ET.fromstring(zf.read(sname))
                texts = [t.text.strip() for t in root.iter(f"{{{_A_NS}}}t") if t.text and t.text.strip()]
                notes_name = f"ppt/notesSlides/notesSlide{idx}.xml"
                notes = ""
                if notes_name in zf.namelist():
                    nroot = ET.fromstring(zf.read(notes_name))
                    notes = " ".join(t.text.strip() for t in nroot.iter(f"{{{_A_NS}}}t") if t.text and t.text.strip())
                slides.append({"slide": idx, "text": "\n".join(texts), "notes": notes})
    except (zipfile.BadZipFile, KeyError, OSError, ET.ParseError) as exc:
        raise OfficeError(f"Could not read PPTX {path}: {exc}") from None
    return {"path": str(path.resolve()), "slide_count": len(slides), "slides": slides}


# ---- CSV Summary ------------------------------------------------------------------------------------------------- #
def csv_summary(path: Path, sample_rows: int = 10) -> dict[str, Any]:
    raw = path.read_bytes()
    encoding = "utf-8-sig"
    text = ""
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            text = raw.decode(enc)
            encoding = enc
            break
        except UnicodeDecodeError:
            continue
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    reader = csv.reader(text.splitlines(), delimiter=delimiter)
    rows = list(reader)
    headers = rows[0] if rows else []
    data_rows = rows[1:] if len(rows) > 1 else []
    return {
        "path": str(path.resolve()),
        "encoding": encoding,
        "columns": headers,
        "column_count": len(headers),
        "row_count": len(data_rows),
        "sample": data_rows[:max(1, min(sample_rows, 50))],
    }


# ---- Folder Office Search ---------------------------------------------------------------------------------------- #
def office_search(root_dir: Path, query: str, limit: int = 30) -> dict[str, Any]:
    if not root_dir.is_dir():
        raise OfficeError(f"Directory not found: {root_dir}")
    needle = query.strip().lower()
    if not needle:
        raise OfficeError("query must be a non-empty string.")
    hits: list[dict[str, Any]] = []
    skip_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv"}
    for cur, dirs, files in os.walk(root_dir):
        dirs[:] = [d for d in dirs if d not in skip_dirs]
        for fname in files:
            p = Path(cur) / fname
            ext = p.suffix.lower()
            if ext not in (".docx", ".xlsx", ".pptx", ".csv", ".tsv", ".txt", ".md"):
                continue
            try:
                if ext == ".docx":
                    text = docx_read(p, max_chars=200_000)["text"]
                elif ext == ".xlsx":
                    data = xlsx_read(p, max_rows=500)
                    text = "\n".join(" ".join(str(c) for c in r) for r in data["rows"])
                elif ext == ".pptx":
                    data = pptx_read(p)
                    text = "\n".join(s["text"] + " " + s["notes"] for s in data["slides"])
                else:
                    text = p.read_text(encoding="utf-8", errors="ignore")[:200_000]
            except Exception:
                continue
            pos = text.lower().find(needle)
            if pos >= 0:
                start = max(0, pos - 60)
                end = min(len(text), pos + len(needle) + 100)
                hits.append({
                    "path": str(p.resolve()),
                    "snippet": " ".join(text[start:end].split()),
                })
                if len(hits) >= limit:
                    return {"query": query, "count": len(hits), "truncated": True, "matches": hits}
    return {"query": query, "count": len(hits), "truncated": False, "matches": hits}


# ---- Office -> PDF via Windows COM ------------------------------------------------------------------------------ #
_PS_TO_PDF = r"""
$src = $env:FH_SRC
$dst = $env:FH_DST
$ext = [System.IO.Path]::GetExtension($src).ToLowerInvariant()
if ($ext -in @('.doc', '.docx', '.rtf')) {
    $app = New-Object -ComObject Word.Application
    $app.Visible = $false
    try {
        $doc = $app.Documents.Open($src, $false, $true)
        $doc.ExportAsFixedFormat($dst, 17)
        $doc.Close($false)
    } finally { $app.Quit() }
} elseif ($ext -in @('.xls', '.xlsx')) {
    $app = New-Object -ComObject Excel.Application
    $app.Visible = $false
    $app.DisplayAlerts = $false
    try {
        $wb = $app.Workbooks.Open($src, $null, $true)
        $wb.ExportAsFixedFormat(0, $dst)
        $wb.Close($false)
    } finally { $app.Quit() }
} elseif ($ext -in @('.ppt', '.pptx')) {
    $app = New-Object -ComObject PowerPoint.Application
    try {
        $pres = $app.Presentations.Open($src, $true, $false, $false)
        $pres.SaveAs($dst, 32)
        $pres.Close()
    } finally { $app.Quit() }
} else {
    throw "Unsupported extension for PDF conversion: $ext"
}
@{ ok = $true; pdf = $dst } | ConvertTo-Json -Compress
"""


def office_to_pdf(src: Path, dst: Path | None = None) -> dict[str, Any]:
    if os.name != "nt":
        raise OfficeError("office_to_pdf requires Microsoft Office COM on Windows.")
    from freehand.plus import computer_win
    out = (dst or src.with_suffix(".pdf")).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        computer_win.run_ps_json(
            _PS_TO_PDF,
            env_extra={"FH_SRC": str(src.resolve()), "FH_DST": str(out.resolve())},
            timeout=60.0,
        )
    except RuntimeError as exc:
        raise OfficeError(f"PDF conversion failed (ensure Microsoft Office is installed): {exc}") from None
    return {"ok": True, "source": str(src.resolve()), "pdf": str(out.resolve()), "bytes": out.stat().st_size}


def call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    args = arguments if isinstance(arguments, dict) else {}
    if name == "docx_read":
        return _json_result(docx_read(_require_file(args.get("path"), (".docx",)),
                                      max_chars=int(args.get("max_chars", 80_000))))
    if name == "docx_write":
        raw_path = str(args.get("path") or "").strip()
        if not raw_path:
            raise OfficeError("path is required.")
        return _json_result(docx_write(
            Path(raw_path).expanduser(),
            title=str(args.get("title") or ""),
            paragraphs=list(args.get("paragraphs") or []),
            tables=list(args.get("tables") or []),
        ))
    if name == "xlsx_read":
        return _json_result(xlsx_read(
            _require_file(args.get("path"), (".xlsx",)),
            sheet=str(args.get("sheet") or "").strip(),
            max_rows=int(args.get("max_rows", 200)),
        ))
    if name == "xlsx_write":
        raw_path = str(args.get("path") or "").strip()
        sheets = args.get("sheets")
        if not raw_path or not isinstance(sheets, dict):
            raise OfficeError("path and sheets (mapping sheet name -> list of rows) are required.")
        return _json_result(xlsx_write(Path(raw_path).expanduser(), sheets))
    if name == "pptx_read":
        return _json_result(pptx_read(_require_file(args.get("path"), (".pptx",))))
    if name == "csv_summary":
        return _json_result(csv_summary(
            _require_file(args.get("path"), (".csv", ".tsv")),
            sample_rows=int(args.get("sample_rows", 10)),
        ))
    if name == "office_search":
        folder = Path(str(args.get("directory") or ".")).expanduser()
        return _json_result(office_search(folder, str(args.get("query") or ""), limit=int(args.get("limit", 30))))
    if name == "office_to_pdf":
        src = _require_file(args.get("path"), (".doc", ".docx", ".rtf", ".xls", ".xlsx", ".ppt", ".pptx"))
        dst_raw = str(args.get("output_path") or "").strip()
        return _json_result(office_to_pdf(src, Path(dst_raw) if dst_raw else None))
    raise KeyError(name)


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "docx_read",
        "description": "Read paragraphs and tables from a Word (.docx) document without needing Word installed.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "max_chars": {"type": "integer"}},
            "required": ["path"],
        },
    },
    {
        "name": "docx_write",
        "description": "Create a Word (.docx) document from title, paragraphs (supports # / ## headings), and tables.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "title": {"type": "string"},
                "paragraphs": {"type": "array", "items": {"type": "string"}},
                "tables": {"type": "array"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "xlsx_read",
        "description": "Read sheet names and row values from an Excel (.xlsx) workbook.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "sheet": {"type": "string", "description": "Optional sheet name (defaults to first sheet)."},
                "max_rows": {"type": "integer", "description": "Maximum rows to return (default 200)."},
            },
            "required": ["path"],
        },
    },
    {
        "name": "xlsx_write",
        "description": "Create an Excel (.xlsx) workbook from a JSON object mapping sheet names to 2D row arrays.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "sheets": {"type": "object", "description": "e.g. {'Summary': [['Name', 'Score'], ['Alice', 95]]}"},
            },
            "required": ["path", "sheets"],
        },
    },
    {
        "name": "pptx_read",
        "description": "Extract slide text and speaker notes from a PowerPoint (.pptx) presentation.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    },
    {
        "name": "csv_summary",
        "description": (
            "Inspect a CSV/TSV file with automatic UTF-8/GBK encoding detection, "
            "columns, row count, and sample."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "sample_rows": {"type": "integer"}},
            "required": ["path"],
        },
    },
    {
        "name": "office_search",
        "description": "Search text across Word, Excel, PowerPoint, CSV, and text files inside a folder.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "directory": {"type": "string"},
                "query": {"type": "string"},
                "limit": {"type": "integer"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "office_to_pdf",
        "description": (
            "Convert a Word, Excel, or PowerPoint file to PDF using installed "
            "Microsoft Office COM on Windows."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "output_path": {"type": "string"}},
            "required": ["path"],
        },
    },
]


def serve(stdin: BinaryIO | None = None, stdout: BinaryIO | None = None) -> int:
    return mcp_stdio.serve(
        server_name="freehand-office",
        tools=TOOL_DEFINITIONS,
        call_tool=call_tool,
        error_types=(OfficeError, ValueError),
        stdin=stdin,
        stdout=stdout,
    )


def main() -> int:
    return serve()


if __name__ == "__main__":
    raise SystemExit(main())
