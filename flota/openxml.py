"""Shared safe XLSX primitives; importer and preview keep their display policies."""
from pathlib import PurePosixPath
from .services.upload_safety import read_xml


def read_shared_strings(workbook):
    if "xl/sharedStrings.xml" not in workbook.namelist():
        return []
    root = read_xml(workbook, "xl/sharedStrings.xml")
    values = []
    for string_item in root.findall("{*}si"):
        texts = [node.text or "" for node in string_item.findall(".//{*}t")]
        values.append("".join(texts))
    return values


def workbook_sheets(workbook, *, fallback=None):
    if fallback and "xl/workbook.xml" not in workbook.namelist():
        return [fallback]
    workbook_xml = read_xml(workbook, "xl/workbook.xml")
    sheet_nodes = workbook_xml.findall(".//{*}sheet")
    if fallback:
        if not sheet_nodes:
            return [fallback]
        sheet_nodes = sheet_nodes[:1]
        if not sheet_nodes[0].attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"):
            return [(sheet_nodes[0].attrib.get("name", fallback[0]), fallback[1])]
    if fallback and "xl/_rels/workbook.xml.rels" not in workbook.namelist():
        rels = {}
    else:
        rels_xml = read_xml(workbook, "xl/_rels/workbook.xml.rels")
        if fallback:
            rels = {rel.attrib.get("Id"): rel.attrib.get("Target", "worksheets/sheet1.xml") for rel in rels_xml.findall("{*}Relationship")}
        else:
            rels = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels_xml.findall("{*}Relationship")}
    sheets = []
    for sheet in sheet_nodes:
        relationship_id = sheet.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
        target = rels.get(relationship_id, "worksheets/sheet1.xml")
        path = target.lstrip("/") if target.startswith("/") else str(PurePosixPath("xl") / target)
        sheets.append((sheet.attrib.get("name", fallback[0] if fallback else ""), path))
    return sheets or ([fallback] if fallback else [])


def cell_value(cell, shared_strings, *, preview=False):
    """Decode cached values; preview alone shows booleans and uncached formulas as text."""
    cell_type = cell.attrib.get("t")
    if cell_type == "inlineStr":
        return "".join(node.text or "" for node in cell.findall(".//{*}t"))
    value_node = cell.find("{*}v")
    if value_node is None or value_node.text is None:
        formula = cell.find("{*}f")
        return f"={formula.text}" if preview and formula is not None and formula.text else ""
    value = value_node.text
    if cell_type == "s":
        try:
            return shared_strings[int(value)]
        except (ValueError, IndexError):
            return value
    if preview and cell_type == "b":
        return "Si" if value == "1" else "No"
    return value


