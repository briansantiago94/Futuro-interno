import csv
import zipfile
from pathlib import PurePosixPath
from xml.etree import ElementTree
from .services.upload_safety import read_xml, column_index as safe_column_index


MAX_ROWS = 25
MAX_COLS = 12


def build_spreadsheet_preview(path, extension):
    extension = extension.lower()
    if extension in {".csv", ".tsv"}:
        return _preview_delimited(path, "\t" if extension == ".tsv" else None)
    if extension == ".xlsx":
        return _preview_xlsx(path)
    return {
        "available": False,
        "message": "La vista previa directa esta disponible para .xlsx, .csv y .tsv. Este archivo se puede descargar.",
    }


def _preview_delimited(path, delimiter):
    encoding = "utf-8-sig"
    try:
        sample = _read_text_sample(path, encoding)
    except UnicodeDecodeError:
        encoding = "cp1252"
        sample = _read_text_sample(path, encoding)

    if delimiter is None:
        try:
            delimiter = csv.Sniffer().sniff(sample).delimiter
        except csv.Error:
            delimiter = ","

    rows = []
    with open(path, newline="", encoding=encoding) as handle:
        reader = csv.reader(handle, delimiter=delimiter)
        for row in reader:
            rows.append(row[:MAX_COLS])
            if len(rows) >= MAX_ROWS:
                break

    return {
        "available": True,
        "sheet_name": "Archivo de texto",
        "rows": rows,
        "truncated": len(rows) == MAX_ROWS,
    }


def _read_text_sample(path, encoding):
    with open(path, encoding=encoding) as handle:
        return handle.read(4096)


def _preview_xlsx(path):
    with zipfile.ZipFile(path) as archive:
        shared_strings = _read_shared_strings(archive)
        sheet_path, sheet_name = _first_sheet(archive)
        if sheet_path not in archive.namelist():
            return {
                "available": False,
                "message": "No se pudo encontrar la primera hoja del archivo.",
            }

        root = read_xml(archive, sheet_path)
        rows = []
        for row_node in root.findall(".//{*}sheetData/{*}row"):
            row_values = []
            for cell in row_node.findall("{*}c"):
                column = _column_index(cell.attrib.get("r", ""))
                if column >= MAX_COLS:
                    continue
                while len(row_values) < column:
                    row_values.append("")
                row_values.append(_cell_value(cell, shared_strings))
            if row_values:
                rows.append(row_values[:MAX_COLS])
            if len(rows) >= MAX_ROWS:
                break

    return {
        "available": True,
        "sheet_name": sheet_name,
        "rows": rows,
        "truncated": len(rows) == MAX_ROWS,
    }


def _read_shared_strings(archive):
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    root = read_xml(archive, "xl/sharedStrings.xml")
    values = []
    for string_item in root.findall("{*}si"):
        texts = [node.text or "" for node in string_item.findall(".//{*}t")]
        values.append("".join(texts))
    return values


def _first_sheet(archive):
    fallback = ("xl/worksheets/sheet1.xml", "Hoja 1")
    if "xl/workbook.xml" not in archive.namelist():
        return fallback

    workbook = read_xml(archive, "xl/workbook.xml")
    first_sheet = workbook.find(".//{*}sheet")
    if first_sheet is None:
        return fallback

    sheet_name = first_sheet.attrib.get("name", "Hoja 1")
    relationship_id = first_sheet.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
    if not relationship_id or "xl/_rels/workbook.xml.rels" not in archive.namelist():
        return fallback[0], sheet_name

    rels = read_xml(archive, "xl/_rels/workbook.xml.rels")
    for relationship in rels.findall("{*}Relationship"):
        if relationship.attrib.get("Id") == relationship_id:
            target = relationship.attrib.get("Target", "worksheets/sheet1.xml")
            if target.startswith("/"):
                path = target.lstrip("/")
            else:
                path = str(PurePosixPath("xl") / target)
            return path, sheet_name
    return fallback[0], sheet_name


def _column_index(cell_reference):
    return safe_column_index(cell_reference or 'A')


def _cell_value(cell, shared_strings):
    cell_type = cell.attrib.get("t")
    if cell_type == "inlineStr":
        texts = [node.text or "" for node in cell.findall(".//{*}t")]
        return "".join(texts)

    value_node = cell.find("{*}v")
    if value_node is None or value_node.text is None:
        formula = cell.find("{*}f")
        if formula is not None and formula.text:
            return f"={formula.text}"
        return ""

    value = value_node.text
    if cell_type == "s":
        try:
            return shared_strings[int(value)]
        except (ValueError, IndexError):
            return value
    if cell_type == "b":
        return "Si" if value == "1" else "No"
    return value
