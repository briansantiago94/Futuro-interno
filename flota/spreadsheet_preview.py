import csv
import zipfile
from .services.upload_safety import read_xml, column_index as safe_column_index


from .openxml import read_shared_strings as _read_shared_strings, workbook_sheets, cell_value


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


def _first_sheet(archive):
    name, path = workbook_sheets(archive, fallback=("Hoja 1", "xl/worksheets/sheet1.xml"))[0]
    return path, name


def _column_index(cell_reference):
    return safe_column_index(cell_reference or 'A')


def _cell_value(cell, shared_strings):
    return cell_value(cell, shared_strings, preview=True)
