from __future__ import annotations

import csv
import json
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from .core import PointRecord


ALIASES = {
    "id": {"id", "point", "point_id", "name", "点号", "点名", "编号"},
    "x": {"x", "e", "east", "easting", "lon", "lng", "longitude", "经度", "东坐标", "x坐标"},
    "y": {"y", "n", "north", "northing", "lat", "latitude", "纬度", "北坐标", "y坐标"},
    "h": {"h", "height", "ellipsoid_height", "大地高", "大地h", "椭球高", "gnss高", "gnss_height"},
    "h85": {"h85", "85", "85高", "85高程", "国家85", "known_h85", "H85_known", "正常高", "高程"},
    "n_egm": {"n", "n_egm", "egm", "egm2008", "geoid", "undulation", "高程异常", "大地水准面差距"},
}


def norm(s: str) -> str:
    text = (
        s.strip()
        .lower()
        .replace(" ", "_")
        .replace("-", "_")
        .replace("（", "(")
        .replace("）", ")")
    )
    for unit in ("(m)", "（m）", "米"):
        text = text.replace(unit, "")
    return text


def detect_delimiter(sample: str) -> str:
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t ;")
        return dialect.delimiter
    except Exception:
        return ","


def has_header(first_row: list[str]) -> bool:
    joined = {norm(c) for c in first_row}
    alias_values = set().union(*ALIASES.values())
    alias_norm = {norm(a) for a in alias_values}
    return bool(joined & alias_norm)


def parse_float(value: str | None, field: str, row_no: int) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except ValueError as exc:
        raise ValueError(f"第 {row_no} 行字段 {field} 不是数字: {value!r}") from exc


def clean_cell(value: object) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if text.endswith(".0"):
        try:
            as_float = float(text)
        except ValueError:
            return text
        if as_float.is_integer():
            return str(int(as_float))
    return text


def excel_col_to_index(letters: str) -> int:
    value = 0
    for ch in letters.upper():
        value = value * 26 + (ord(ch) - ord("A") + 1)
    return value - 1


def read_xlsx_rows(path: str | Path) -> list[list[str]]:
    ns = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    p = Path(path)
    with zipfile.ZipFile(p) as zf:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for item in root.findall("a:si", ns):
                texts = [node.text or "" for node in item.findall(".//a:t", ns)]
                shared_strings.append("".join(texts))

        workbook = ET.fromstring(zf.read("xl/workbook.xml"))
        first_sheet = workbook.find(".//a:sheets/a:sheet", ns)
        if first_sheet is None:
            return []
        rel_id = first_sheet.attrib[
            "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        ]
        rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        target = None
        for rel in rels:
            if rel.attrib.get("Id") == rel_id:
                target = rel.attrib["Target"]
                break
        if target is None:
            return []
        sheet_path = "xl/" + target.lstrip("/")
        sheet_root = ET.fromstring(zf.read(sheet_path))

        rows: list[list[str]] = []
        for row_node in sheet_root.findall(".//a:sheetData/a:row", ns):
            cells: dict[int, str] = {}
            max_col = -1
            for cell in row_node.findall("a:c", ns):
                ref = cell.attrib.get("r", "")
                col_letters = "".join(ch for ch in ref if ch.isalpha())
                col_index = excel_col_to_index(col_letters) if col_letters else max_col + 1
                max_col = max(max_col, col_index)
                cell_type = cell.attrib.get("t")
                value_node = cell.find("a:v", ns)
                inline_node = cell.find("a:is/a:t", ns)
                if inline_node is not None:
                    value = inline_node.text or ""
                elif value_node is None:
                    value = ""
                elif cell_type == "s":
                    idx = int(value_node.text or "0")
                    value = shared_strings[idx] if idx < len(shared_strings) else ""
                else:
                    value = value_node.text or ""
                cells[col_index] = clean_cell(value)
            row = [cells.get(i, "") for i in range(max_col + 1)]
            if any(cell.strip() for cell in row):
                rows.append(row)
        return rows


def read_text(path: Path) -> str:
    encodings = ("utf-8-sig", "utf-8", "gbk", "cp936")
    last_error = None
    for encoding in encodings:
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError as exc:
            last_error = exc
    raise ValueError(f"无法识别文件编码: {path}") from last_error


def read_tabular_rows(path: str | Path) -> tuple[list[str] | None, list[list[str]]]:
    p = Path(path)
    if p.suffix.lower() == ".xlsx":
        rows = read_xlsx_rows(p)
        if not rows:
            return None, []
        if has_header(rows[0]):
            return rows[0], rows[1:]
        return None, rows
    text = read_text(p)
    delimiter = detect_delimiter(text[:2048])
    rows = [[clean_cell(c) for c in row] for row in csv.reader(text.splitlines(), delimiter=delimiter) if row and any(c.strip() for c in row)]
    if not rows:
        return None, []
    if has_header(rows[0]):
        return rows[0], rows[1:]
    return None, rows


def column_map(header: list[str]) -> dict[str, int]:
    result = {}
    nh = [norm(h) for h in header]
    for canonical, names in ALIASES.items():
        for i, h in enumerate(nh):
            if h in {norm(n) for n in names}:
                result[canonical] = i
                break
    return result


def row_value(row: list[str], idx: int | None) -> str | None:
    if idx is None or idx >= len(row):
        return None
    v = row[idx].strip()
    return v if v != "" else None


def read_points(path: str | Path, kind: str) -> list[PointRecord]:
    """读取测点/控制点。

    有表头时识别常用字段名；无表头时：
    - survey: id, [blank/name], x, y, h, [N]
    - control: id, [blank/name], x, y, h, H85, [N]
    """
    header, rows = read_tabular_rows(path)
    points: list[PointRecord] = []
    if header:
        cmap = column_map(header)
        required = ["x", "y", "h"]
        if kind == "control":
            required.append("h85")
        missing = [f for f in required if f not in cmap]
        if missing:
            raise ValueError(f"{path} 缺少必要列: {', '.join(missing)}")
        for row_no, row in enumerate(rows, start=2):
            pid = row_value(row, cmap.get("id")) or str(row_no - 1)
            points.append(PointRecord(
                id=pid,
                x=parse_float(row_value(row, cmap.get("x")), "x", row_no),
                y=parse_float(row_value(row, cmap.get("y")), "y", row_no),
                h=parse_float(row_value(row, cmap.get("h")), "h", row_no),
                h85=parse_float(row_value(row, cmap.get("h85")), "h85", row_no),
                n_egm=parse_float(row_value(row, cmap.get("n_egm")), "n_egm", row_no),
            ))
    else:
        for row_no, row in enumerate(rows, start=1):
            # 兼容 id,,x,y,h 这种 DAT。
            if len(row) >= 5 and row[1] == "":
                pid, x_i, y_i, h_i = row[0], 2, 3, 4
                h85_i = 5 if kind == "control" else None
                n_i = 6 if kind == "control" else 5
            else:
                pid, x_i, y_i, h_i = row[0], 1, 2, 3
                h85_i = 4 if kind == "control" else None
                n_i = 5 if kind == "control" else 4
            points.append(PointRecord(
                id=pid or str(row_no),
                x=parse_float(row_value(row, x_i), "x", row_no),
                y=parse_float(row_value(row, y_i), "y", row_no),
                h=parse_float(row_value(row, h_i), "h", row_no),
                h85=parse_float(row_value(row, h85_i), "h85", row_no),
                n_egm=parse_float(row_value(row, n_i), "n_egm", row_no),
            ))
    for p in points:
        if p.x is None or p.y is None or p.h is None:
            raise ValueError(f"点 {p.id} 缺少 x/y/h")
        if kind == "control" and p.h85 is None:
            raise ValueError(f"控制点 {p.id} 缺少 85 高程 h85")
    return points


def read_egm_grid(path: str | Path) -> list[tuple[float, float, float]]:
    header, rows = read_tabular_rows(path)
    grid = []
    if header:
        cmap = column_map(header)
        for f in ["x", "y", "n_egm"]:
            if f not in cmap:
                raise ValueError(f"EGM 文件缺少列 {f}。支持列名 x/y/n_egm 或 lon/lat/N")
        for row_no, row in enumerate(rows, start=2):
            grid.append((
                parse_float(row_value(row, cmap["x"]), "x", row_no),
                parse_float(row_value(row, cmap["y"]), "y", row_no),
                parse_float(row_value(row, cmap["n_egm"]), "n_egm", row_no),
            ))
    else:
        for row_no, row in enumerate(rows, start=1):
            grid.append((
                parse_float(row_value(row, 0), "x", row_no),
                parse_float(row_value(row, 1), "y", row_no),
                parse_float(row_value(row, 2), "n_egm", row_no),
            ))
    return grid


def _ensure_parent(p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)


def write_dict_csv(path: str | Path, rows: list[dict]) -> None:
    p = Path(path)
    _ensure_parent(p)
    if not rows:
        p.write_text("", encoding="utf-8")
        return
    fields = list(rows[0].keys())
    with p.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def format_table_value(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, float):
        return f"{value:.12g}"
    return str(value)


def write_chinese_csv(path: str | Path, rows: list[dict], columns: list[tuple[str, str]]) -> None:
    p = Path(path)
    _ensure_parent(p)
    with p.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow([title for _, title in columns])
        for row in rows:
            writer.writerow([format_table_value(row.get(key)) for key, _ in columns])


def write_cass_dat(path: str | Path, rows: list[dict]) -> None:
    """Write a South CASS style DAT: point_id,,x,y,height."""
    p = Path(path)
    _ensure_parent(p)
    lines = []
    for index, row in enumerate(rows, start=1):
        point_id = str(row.get("id") or index).strip() or str(index)
        x = float(row["x"])
        y = float(row["y"])
        h85 = float(row["H85_final"])
        lines.append(f"{point_id},,{x:.3f},{y:.3f},{h85:.3f}")
    p.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="gbk")


def build_height_difference_rows(rows: list[dict]) -> list[dict]:
    out = []
    for row in rows:
        h = row.get("h")
        h85 = row.get("H85_final")
        diff = None if h is None or h85 is None else h85 - h
        out.append({
            "id": row.get("id"),
            "x": row.get("x"),
            "y": row.get("y"),
            "h": h,
            "H85_final": h85,
            "height_difference": diff,
            "N_egm": row.get("N_egm"),
            "correction_final": row.get("correction_final"),
            "inside_hull": row.get("inside_hull"),
            "outside_distance": row.get("outside_distance"),
            "reliability": row.get("reliability"),
        })
    return out


def _excel_col_name(index: int) -> str:
    name = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        name = chr(65 + rem) + name
    return name


def _xlsx_cell(value: object, row_index: int, col_index: int) -> str:
    ref = f"{_excel_col_name(col_index)}{row_index}"
    if value is None:
        return f'<c r="{ref}"/>'
    if isinstance(value, bool):
        return f'<c r="{ref}" t="inlineStr"><is><t>{"是" if value else "否"}</t></is></c>'
    if isinstance(value, int) and not isinstance(value, bool):
        return f'<c r="{ref}"><v>{value}</v></c>'
    if isinstance(value, float):
        return f'<c r="{ref}"><v>{value:.12g}</v></c>'
    text = escape(str(value))
    return f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>'


def _xlsx_sheet_xml(rows: list[list[object]]) -> str:
    sheet_rows = []
    for row_index, row in enumerate(rows, start=1):
        cells = "".join(_xlsx_cell(value, row_index, col_index) for col_index, value in enumerate(row))
        sheet_rows.append(f'<row r="{row_index}">{cells}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheetData>'
        + "".join(sheet_rows)
        + '</sheetData></worksheet>'
    )


def write_xlsx(path: str | Path, sheets: list[tuple[str, list[list[object]]]]) -> None:
    p = Path(path)
    _ensure_parent(p)
    safe_sheets = [(name[:31] or f"Sheet{i}", rows) for i, (name, rows) in enumerate(sheets, start=1)]
    workbook_sheets = []
    workbook_rels = []
    content_types = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
    ]
    for index, (name, _) in enumerate(safe_sheets, start=1):
        sheet_name = escape(name)
        workbook_sheets.append(f'<sheet name="{sheet_name}" sheetId="{index}" r:id="rId{index}"/>')
        workbook_rels.append(
            f'<Relationship Id="rId{index}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{index}.xml"/>'
        )
        content_types.append(
            f'<Override PartName="/xl/worksheets/sheet{index}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
    content_types.append("</Types>")
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets>'
        + "".join(workbook_sheets)
        + '</sheets></workbook>'
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )
    workbook_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(workbook_rels)
        + '</Relationships>'
    )
    with zipfile.ZipFile(p, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "".join(content_types))
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels_xml)
        for index, (_, rows) in enumerate(safe_sheets, start=1):
            zf.writestr(f"xl/worksheets/sheet{index}.xml", _xlsx_sheet_xml(rows))


def _docx_text(text: object) -> str:
    return escape("" if text is None else str(text))


def _docx_paragraph(text: object, style: str | None = None) -> str:
    p_style = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{p_style}<w:r><w:t>{_docx_text(text)}</w:t></w:r></w:p>"


def _docx_table(rows: list[list[object]]) -> str:
    xml_rows = []
    for row in rows:
        cells = []
        for value in row:
            cells.append(
                "<w:tc><w:tcPr><w:tcW w:w=\"2400\" w:type=\"dxa\"/></w:tcPr>"
                f"{_docx_paragraph(value)}</w:tc>"
            )
        xml_rows.append("<w:tr>" + "".join(cells) + "</w:tr>")
    return (
        "<w:tbl><w:tblPr><w:tblW w:w=\"0\" w:type=\"auto\"/>"
        "<w:tblBorders>"
        "<w:top w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"auto\"/>"
        "<w:left w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"auto\"/>"
        "<w:bottom w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"auto\"/>"
        "<w:right w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"auto\"/>"
        "<w:insideH w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"auto\"/>"
        "<w:insideV w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"auto\"/>"
        "</w:tblBorders></w:tblPr>"
        + "".join(xml_rows)
        + "</w:tbl>"
    )


def write_docx_report(path: str | Path, sections: list[dict]) -> None:
    p = Path(path)
    _ensure_parent(p)
    body_parts = []
    for section in sections:
        title = section.get("title")
        if title:
            body_parts.append(_docx_paragraph(title, "Heading1"))
        for paragraph in section.get("paragraphs", []):
            body_parts.append(_docx_paragraph(paragraph))
        for table in section.get("tables", []):
            body_parts.append(_docx_table(table))
        for line in section.get("lines", []):
            body_parts.append(_docx_paragraph(line))

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:body>'
        + "".join(body_parts)
        + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr>'
        '</w:body></w:document>'
    )
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:style w:type="paragraph" w:styleId="Heading1">'
        '<w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/>'
        '<w:pPr><w:spacing w:before="240" w:after="120"/></w:pPr>'
        '<w:rPr><w:b/><w:sz w:val="32"/></w:rPr>'
        '</w:style>'
        '</w:styles>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
        '</Types>'
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '</Relationships>'
    )
    doc_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        '</Relationships>'
    )
    with zipfile.ZipFile(p, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("word/document.xml", document_xml)
        zf.writestr("word/_rels/document.xml.rels", doc_rels)
        zf.writestr("word/styles.xml", styles_xml)


def write_json(path: str | Path, data: dict) -> None:
    p = Path(path)
    _ensure_parent(p)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
