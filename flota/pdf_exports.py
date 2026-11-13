"""Exportaciones locales, sin servicios externos ni archivos temporales."""

from io import BytesIO
from math import ceil
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile
from xml.sax.saxutils import escape as xml_escape

from django.conf import settings
from django.contrib.staticfiles import finders
from django.http import FileResponse, HttpResponse
from django.utils.html import escape
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


DARK = colors.HexColor("#14263a")
HEADER = colors.HexColor("#eef3ef")
EXPORT_FORMATS = {"pdf", "xlsx", "docx", "print"}
MIME_TYPES = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def _text(value):
    return escape(str(value if value not in (None, "") else "-"))


def _plain(value):
    return str(value if value not in (None, "") else "-")


def _safe_xml_text(value):
    text = _plain(value)
    text = "".join(
        character
        for character in text
        if character in "\t\n\r" or ord(character) >= 32
    )
    if text.startswith(('=', '+', '@')) or (
        text.startswith('-') and text not in {'-', '--'} and
        not re.fullmatch(r'-(?:0|[1-9]\d*)(?:[.,]\d+)?', text)
    ):
        text = "'" + text
    return text


def _xml(value):
    return xml_escape(_safe_xml_text(value), {'"': "&quot;", "'": "&apos;"})


def _exported_at_label():
    return f"Generado: {timezone.localtime():%d/%m/%Y %H:%M}"


def export_format(value):
    selected = str(value or "pdf").lower()
    return selected if selected in EXPORT_FORMATS else "pdf"


def _filename(filename, extension):
    stem = filename.rsplit(".", 1)[0]
    return f"{stem}.{extension}"


def _download(content, filename, content_type):
    response = HttpResponse(content, content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _sections(sections):
    normalized = []
    for section in sections:
        normalized.append(
            {
                "title": section.get("title", ""),
                "headers": list(section["headers"]),
                "rows": [list(row) for row in section.get("rows", [])],
            }
        )
    return normalized


def _document(buffer, title):
    page_size = landscape(A4)
    return SimpleDocTemplate(
        buffer, pagesize=page_size, leftMargin=12 * mm, rightMargin=12 * mm,
        topMargin=13 * mm, bottomMargin=13 * mm, title=title,
        author="Futuro Construcciones",
    )


def _styles():
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "FuturoTitle",
        parent=styles["Heading1"],
        textColor=DARK,
        fontName="Helvetica-Bold",
        fontSize=17,
        leading=21,
        spaceAfter=2 * mm,
    )
    subtitle_style = ParagraphStyle(
        "FuturoSubtitle",
        parent=styles["Normal"],
        textColor=colors.HexColor("#4f6472"),
        fontSize=9,
        leading=12,
        spaceAfter=6 * mm,
    )
    cell_style = ParagraphStyle("FuturoCell", parent=styles["Normal"], fontSize=7.5, leading=9)
    header_style = ParagraphStyle(
        "FuturoHeader",
        parent=cell_style,
        textColor=DARK,
        fontName="Helvetica-Bold",
        alignment=TA_CENTER,
    )
    section_style = ParagraphStyle(
        "FuturoSection", parent=styles["Heading2"], textColor=DARK,
        fontName="Helvetica-Bold", fontSize=12, leading=15, spaceAfter=4 * mm,
    )
    return title_style, subtitle_style, cell_style, header_style, section_style


def _brand_header(document, title, period_label, title_style, subtitle_style):
    # Los buscadores de estáticos encuentran el logo con o sin collectstatic.
    logo_path = Path(finders.find("flota/brand-logo.png") or Path(settings.STATIC_ROOT) / "flota" / "brand-logo.png")
    if not logo_path.exists():
        raise FileNotFoundError(f"No se encontró el logo para el PDF: {logo_path}")
    logo = Image(str(logo_path), width=24 * mm, height=24 * mm)
    logo.hAlign = "LEFT"
    text = [
        Paragraph(_text(title), title_style),
        Paragraph(_text(period_label), subtitle_style),
    ]
    header = Table(
        [[logo, text]],
        colWidths=[30 * mm, document.width - 30 * mm],
        hAlign="LEFT",
    )
    header.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    return [header, Spacer(1, 3 * mm)]


def _table(headers, rows, cell_style, header_style, widths):

    table_data = [[Paragraph(_text(value), header_style) for value in headers]]
    if rows:
        table_data.extend(
            [Paragraph(_text(value), cell_style) for value in row]
            for row in rows
        )
    else:
        table_data.append([Paragraph("Sin registros para el período seleccionado.", cell_style)] + [""] * (len(headers) - 1))

    table = Table(table_data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), HEADER),
                ("TEXTCOLOR", (0, 0), (-1, 0), DARK),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#d5dfda")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 2.5 * mm),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2.5 * mm),
                ("TOPPADDING", (0, 0), (-1, -1), 2 * mm),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2 * mm),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#fbfcfb")]),
            ]
        )
    )
    return table


def export_table_pdf(title, period_label, headers, rows, filename, widths=None):
    """Crea un PDF de tabla apaisado y lo devuelve como descarga directa."""
    buffer = BytesIO()
    document = _document(buffer, title)
    title_style, subtitle_style, cell_style, header_style, _section_style = _styles()
    if widths is None:
        available = landscape(A4)[0] - document.leftMargin - document.rightMargin
        widths = [available / len(headers)] * len(headers)
    document.build(
        _brand_header(document, title, period_label, title_style, subtitle_style)
        + [_table(headers, rows, cell_style, header_style, widths)]
    )
    buffer.seek(0)
    return FileResponse(buffer, as_attachment=True, filename=filename, content_type="application/pdf")


def export_vehicle_usage_pdf(period_label, summary_rows, detail_rows, filename):
    """Exporta primero el resumen por vehículo y luego el detalle de salidas."""
    title = "Uso de vehículos"
    buffer = BytesIO()
    document = _document(buffer, title)
    title_style, subtitle_style, cell_style, header_style, section_style = _styles()
    story = _brand_header(document, title, period_label, title_style, subtitle_style) + [
        Paragraph("Resumen por vehículo", section_style),
        _table(
            ["Vehículo", "Obra / destino", "Viajes", "Kilometraje"], summary_rows,
            cell_style, header_style, [150, 230, 80, 120],
        ),
        PageBreak(),
        *_brand_header(document, title, period_label, title_style, subtitle_style),
        Paragraph("Detalle de salidas", section_style),
        _table(
            ["Fecha", "Salida", "Entrada", "Vehículo", "Remito", "Obra", "Chofer", "KM"], detail_rows,
            cell_style, header_style, [62, 48, 54, 82, 58, 104, 88, 38],
        ),
    ]
    document.build(story)
    buffer.seek(0)
    return FileResponse(buffer, as_attachment=True, filename=filename, content_type="application/pdf")


def _column_name(index):
    name = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def _logo_bytes():
    path = Path(finders.find("flota/brand-logo.png") or Path(settings.STATIC_ROOT) / "flota" / "brand-logo.png")
    return path.read_bytes()


def _column_widths(sections):
    count = max(len(section["headers"]) for section in sections)
    widths = [12] * count
    for section in sections:
        for index, header in enumerate(section["headers"]):
            values = [header] + [row[index] for row in section["rows"] if index < len(row)]
            longest_word = max((len(word) for value in values for word in _plain(value).split()), default=0)
            longest_line = max((len(line) for value in values for line in _plain(value).splitlines()), default=0)
            widths[index] = max(widths[index], min(52, max(min(longest_line + 3, 42), longest_word + 3)))
    return widths


def _wrapped_lines(value, width):
    usable = max(4, width - 3)
    total = 0
    for line in _plain(value).splitlines() or [""]:
        current = 0
        for word in line.split() or [""]:
            size = len(word)
            if current and current + size + 1 > usable:
                total += 1
                current = size
            else:
                current += size + (1 if current else 0)
        total += max(1, ceil(current / usable))
    return max(1, total)


def _xlsx_styles():
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="5"><font><sz val="10"/><name val="Arial"/><color rgb="FF14263A"/></font>'
        '<font><b/><sz val="17"/><name val="Arial"/><color rgb="FF14263A"/></font>'
        '<font><sz val="10"/><name val="Arial"/><color rgb="FF4F6472"/></font>'
        '<font><b/><sz val="10"/><name val="Arial"/><color rgb="FF14263A"/></font>'
        '<font><b/><sz val="12"/><name val="Arial"/><color rgb="FF14263A"/></font></fonts>'
        '<fills count="4"><fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFEEF3EF"/><bgColor indexed="64"/></patternFill></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFFBFCFB"/><bgColor indexed="64"/></patternFill></fill></fills>'
        '<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border>'
        '<border><left style="thin"><color rgb="FF202020"/></left>'
        '<right style="thin"><color rgb="FF202020"/></right>'
        '<top style="thin"><color rgb="FF202020"/></top>'
        '<bottom style="thin"><color rgb="FF202020"/></bottom><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="7">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="center"/></xf>'
        '<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="3" fillId="2" borderId="1" xfId="0" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="4" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="center"/></xf>'
        '</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
        '</styleSheet>'
    )


def _xlsx_sheet(title, period_label, sections, meta):
    widths = _column_widths(sections)
    last_column = _column_name(len(widths))
    row_number = 1
    rows = []
    merges = []
    first_header = None

    def add_row(values, style=0, height=None, merge=False, text_merge=False):
        nonlocal row_number
        cells = []
        for column, value in enumerate(values, start=1):
            reference = f"{_column_name(column)}{row_number}"
            if value in (None, ""):
                continue
            cells.append(f'<c r="{reference}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{_xml(value)}</t></is></c>')
        if merge and len(widths) > 1:
            merges.append(f'<mergeCell ref="A{row_number}:{last_column}{row_number}"/>')
        if text_merge and len(widths) > 3:
            merges.append(f'<mergeCell ref="C{row_number}:{last_column}{row_number}"/>')
        height_attr = f' ht="{height}" customHeight="1"' if height else ""
        rows.append(f'<row r="{row_number}"{height_attr}>{"".join(cells)}</row>')
        row_number += 1

    # The logo occupies A1:B5; report text starts in C, as in the PDF header.
    for _ in range(2):
        add_row([], height=22)
    add_row(["", "", title], style=1, height=28, text_merge=True)
    add_row(["", "", period_label], style=2, height=max(23, 15 * _wrapped_lines(period_label, sum(widths[2:]))), text_merge=True)
    add_row(["", "", _exported_at_label()], style=2, height=22, text_merge=True)
    add_row([], height=12)
    for label, value in meta or []:
        add_row([f"{label}: {value}"], style=2, height=22, merge=True)
    add_row([], height=10)
    for section_index, section in enumerate(sections):
        if section["title"]:
            add_row([section["title"]], style=6, height=28, merge=True)
        if first_header is None:
            first_header = row_number
        add_row(section["headers"], style=3, height=28)
        if section["rows"]:
            for index, row in enumerate(section["rows"]):
                lines = max(_wrapped_lines(value, widths[column]) for column, value in enumerate(row))
                add_row(row, style=4, height=min(409, max(27, lines * 15 + 10)))
        else:
            add_row(["Sin registros para el período seleccionado."], style=4, height=28, merge=True)
        if section_index < len(sections) - 1:
            add_row([], height=13)

    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>'
        '<sheetViews><sheetView showGridLines="0" workbookViewId="0">'
        f'<pane ySplit="{first_header or 1}" topLeftCell="A{(first_header or 1) + 1}" activePane="bottomLeft" state="frozen"/>'
        '</sheetView></sheetViews>'
        '<sheetFormatPr defaultRowHeight="15"/>'
        '<cols>' + ''.join(f'<col min="{i}" max="{i}" width="{width}" customWidth="1"/>' for i, width in enumerate(widths, 1)) + '</cols>'
        f"<sheetData>{''.join(rows)}</sheetData>"
        + (f'<mergeCells count="{len(merges)}">{"".join(merges)}</mergeCells>' if merges else '')
        + f'<printOptions horizontalCentered="1"/><pageMargins left="0.35" right="0.35" top="0.5" bottom="0.5" header="0.2" footer="0.2"/>'
        f'<pageSetup paperSize="9" orientation="landscape" fitToWidth="1" fitToHeight="0"/><drawing r:id="rId1"/>'
        "</worksheet>"
    )


def _xlsx_bytes(title, period_label, sections, meta):
    first_header = 8 + len(meta or []) + bool(sections[0]["title"])
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as package:
        package.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '<Override PartName="/xl/drawings/drawing1.xml" ContentType="application/vnd.openxmlformats-officedocument.drawing+xml"/>'
            '<Default Extension="png" ContentType="image/png"/>'
            "</Types>",
        )
        package.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        package.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Reporte" sheetId="1" r:id="rId1"/></sheets>'
            f'<definedNames><definedName name="_xlnm.Print_Titles" localSheetId="0">&apos;Reporte&apos;!$1:${first_header}</definedName></definedNames>'
            '<calcPr calcId="0"/>'
            '</workbook>',
        )
        package.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            "</Relationships>",
        )
        package.writestr("xl/styles.xml", _xlsx_styles())
        package.writestr("xl/worksheets/_rels/sheet1.xml.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" Target="../drawings/drawing1.xml"/></Relationships>')
        package.writestr("xl/drawings/_rels/drawing1.xml.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/logo.png"/></Relationships>')
        package.writestr("xl/drawings/drawing1.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><xdr:oneCellAnchor><xdr:from><xdr:col>0</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>0</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from><xdr:ext cx="864000" cy="864000"/><xdr:pic><xdr:nvPicPr><xdr:cNvPr id="1" name="Logo Futuro Construcciones"/><xdr:cNvPicPr/></xdr:nvPicPr><xdr:blipFill><a:blip xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:embed="rId1"/><a:stretch><a:fillRect/></a:stretch></xdr:blipFill><xdr:spPr><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></xdr:spPr></xdr:pic><xdr:clientData/></xdr:oneCellAnchor></xdr:wsDr>')
        package.writestr("xl/media/logo.png", _logo_bytes())
        package.writestr("xl/worksheets/sheet1.xml", _xlsx_sheet(title, period_label, sections, meta))
    return buffer.getvalue()


def _word_paragraph(text, style="", keep_next=False):
    properties = (f'<w:pStyle w:val="{style}"/>' if style else "") + ('<w:keepNext/>' if keep_next else '')
    paragraph_style = f'<w:pPr>{properties}</w:pPr>' if properties else ""
    return f"<w:p>{paragraph_style}<w:r><w:t xml:space=\"preserve\">{_xml(text)}</w:t></w:r></w:p>"


def _word_cell(value, width, header=False, shaded=False, span=1):
    shading = '<w:shd w:fill="EEF3EF"/>' if header else ('<w:shd w:fill="FBFCFB"/>' if shaded else '')
    run_style = "<w:rPr><w:b/></w:rPr>" if header else ""
    return (
        f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{shading}'
        + (f'<w:gridSpan w:val="{span}"/>' if span > 1 else '')
        + '<w:vAlign w:val="center"/></w:tcPr>'
        f'<w:p><w:pPr><w:spacing w:after="0"/></w:pPr><w:r>{run_style}'
        f'<w:t xml:space="preserve">{_xml(value)}</w:t></w:r></w:p></w:tc>'
    )


def _word_table(headers, rows, widths):
    total = sum(widths[:len(headers)])
    column_widths = [round(width / total * 15400) for width in widths[:len(headers)]]
    table_rows = [
        '<w:tr><w:trPr><w:tblHeader/><w:cantSplit/></w:trPr>'
        + "".join(_word_cell(header, column_widths[index], header=True) for index, header in enumerate(headers)) + "</w:tr>"
    ]
    if rows:
        table_rows.extend(
            '<w:tr><w:trPr><w:cantSplit/></w:trPr>'
            + "".join(_word_cell(value, column_widths[index], shaded=row_index % 2 == 1) for index, value in enumerate(row)) + "</w:tr>"
            for row_index, row in enumerate(rows)
        )
    else:
        table_rows.append('<w:tr><w:trPr><w:cantSplit/></w:trPr>' + _word_cell("Sin registros para el período seleccionado.", 15400, span=len(headers)) + "</w:tr>")
    return (
        '<w:tbl><w:tblPr><w:tblW w:w="15400" w:type="dxa"/><w:tblLayout w:type="fixed"/>'
        '<w:tblBorders><w:top w:val="single" w:sz="4" w:color="D5DFDA"/>'
        '<w:left w:val="single" w:sz="4" w:color="D5DFDA"/>'
        '<w:bottom w:val="single" w:sz="4" w:color="D5DFDA"/>'
        '<w:right w:val="single" w:sz="4" w:color="D5DFDA"/>'
        '<w:insideH w:val="single" w:sz="4" w:color="D5DFDA"/>'
        '<w:insideV w:val="single" w:sz="4" w:color="D5DFDA"/></w:tblBorders>'
        '<w:tblCellMar><w:top w:w="95" w:type="dxa"/><w:left w:w="105" w:type="dxa"/>'
        '<w:bottom w:w="95" w:type="dxa"/><w:right w:w="105" w:type="dxa"/></w:tblCellMar></w:tblPr>'
        '<w:tblGrid>' + ''.join(f'<w:gridCol w:w="{width}"/>' for width in column_widths) + '</w:tblGrid>'
        + "".join(table_rows)
        + "</w:tbl>"
    )


def _word_logo():
    return (
        '<w:r><w:drawing><wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" distT="0" distB="0" distL="0" distR="0">'
        '<wp:extent cx="864000" cy="864000"/><wp:docPr id="1" name="Logo Futuro Construcciones"/>'
        '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:nvPicPr><pic:cNvPr id="1" name="Logo Futuro Construcciones"/>'
        '<pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="rId2"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="864000" cy="864000"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
        '</a:graphicData></a:graphic></wp:inline></w:drawing></w:r>'
    )


def _word_header(title, period_label):
    return (
        '<w:tbl><w:tblPr><w:tblW w:w="15400" w:type="dxa"/><w:tblBorders><w:top w:val="nil"/>'
        '<w:left w:val="nil"/><w:bottom w:val="nil"/><w:right w:val="nil"/>'
        '<w:insideH w:val="nil"/><w:insideV w:val="nil"/></w:tblBorders></w:tblPr>'
        '<w:tblGrid><w:gridCol w:w="1800"/><w:gridCol w:w="13600"/></w:tblGrid><w:tr>'
        '<w:tc><w:tcPr><w:tcW w:w="1800" w:type="dxa"/><w:vAlign w:val="center"/></w:tcPr><w:p>'
        + _word_logo() + '</w:p></w:tc>'
        '<w:tc><w:tcPr><w:tcW w:w="13600" w:type="dxa"/><w:vAlign w:val="center"/></w:tcPr>'
        + _word_paragraph(title, "Title") + _word_paragraph(period_label, "Subtitle") + '</w:tc></w:tr></w:tbl>'
    )


def _docx_bytes(title, period_label, sections, meta):
    body = [
        _word_header(title, period_label),
        _word_paragraph(_exported_at_label(), "Subtitle"),
    ]
    for label, value in meta or []:
        body.append(_word_paragraph(f"{label}: {value}"))
    for section in sections:
        if section["title"]:
            body.append(_word_paragraph(section["title"], "Heading1", keep_next=True))
        body.append(_word_table(section["headers"], section["rows"], _column_widths(sections)))
        body.append('<w:p><w:pPr><w:spacing w:after="0"/></w:pPr></w:p>')
    body.append(
        '<w:sectPr><w:pgSz w:w="16838" w:h="11906" w:orient="landscape"/>'
        '<w:pgMar w:top="600" w:right="690" w:bottom="600" w:left="690" w:header="360" w:footer="360" w:gutter="0"/></w:sectPr>'
    )
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<w:body>{''.join(body)}</w:body></w:document>"
    )
    styles = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial"/><w:sz w:val="19"/><w:color w:val="14263A"/></w:rPr></w:rPrDefault></w:docDefaults>'
        '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:pPr><w:spacing w:after="80"/></w:pPr><w:rPr><w:b/><w:color w:val="14263A"/><w:sz w:val="34"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Subtitle"><w:name w:val="Subtitle"/><w:rPr><w:color w:val="4F6472"/><w:sz w:val="19"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="Heading 1"/><w:pPr><w:spacing w:before="220" w:after="100"/></w:pPr><w:rPr><w:b/><w:color w:val="14263A"/><w:sz w:val="24"/></w:rPr></w:style>'
        "</w:styles>"
    )
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as package:
        package.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
            '<Default Extension="png" ContentType="image/png"/>'
            "</Types>",
        )
        package.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            "</Relationships>",
        )
        package.writestr("word/_rels/document.xml.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/logo.png"/></Relationships>')
        package.writestr("word/media/logo.png", _logo_bytes())
        package.writestr("word/document.xml", document)
        package.writestr("word/styles.xml", styles)
    return buffer.getvalue()


def _print_html(title, period_label, sections, meta):
    column_count = max((len(section["headers"]) for section in sections), default=1)
    orientation = "landscape" if column_count > 5 else "portrait"
    meta_items = "".join(f"<div><span>{escape(_plain(label))}</span><strong>{escape(_plain(value))}</strong></div>" for label, value in (meta or []))
    section_html = []
    for section in sections:
        headers = "".join(f"<th>{escape(_plain(header))}</th>" for header in section["headers"])
        if section["rows"]:
            body = "".join(
                "<tr>" + "".join(f"<td>{escape(_plain(value))}</td>" for value in row) + "</tr>"
                for row in section["rows"]
            )
        else:
            body = f'<tr><td colspan="{len(section["headers"])}">Sin registros para el período seleccionado.</td></tr>'
        section_html.append(
            f'<section class="print-section">'
            f'{"<h2>" + escape(_plain(section["title"])) + "</h2>" if section["title"] else ""}'
            f"<table><thead><tr>{headers}</tr></thead><tbody>{body}</tbody></table></section>"
        )
    return (
        "<!doctype html><html lang=\"es\"><head><meta charset=\"utf-8\">"
        f"<title>{escape(_plain(title))}</title>"
        "<style>"
        f"@page{{size:A4 {orientation};margin:12mm;}}"
        "body{font-family:Segoe UI,Arial,sans-serif;color:#111;margin:0;background:#fff;font-size:11px;}"
        "header{display:flex;justify-content:space-between;gap:16px;align-items:flex-start;margin-bottom:14px;border-bottom:2px solid #14263a;padding-bottom:10px;}"
        "h1{font-size:22px;margin:0 0 4px;color:#14263a;}h2{font-size:14px;margin:18px 0 8px;color:#14263a;}"
        ".period,.generated{color:#4f6472;margin:0;}.meta{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;margin:10px 0 14px;}"
        ".meta div{border:1px solid #d5dfda;padding:6px;break-inside:avoid;}.meta span{display:block;color:#4f6472;font-size:9px;text-transform:uppercase;font-weight:700;}.meta strong{display:block;margin-top:2px;}"
        "table{width:100%;border-collapse:collapse;table-layout:fixed;margin-bottom:12px;}thead{display:table-header-group;}tr{break-inside:avoid;}th,td{border:1px solid #cfd8d3;padding:5px 6px;vertical-align:top;word-wrap:break-word;}th{background:#eef3ef;color:#14263a;font-weight:700;}"
        "@media print{button{display:none!important;}.print-section{break-inside:auto;}}"
        "</style></head><body>"
        f"<header><div><h1>{escape(_plain(title))}</h1><p class=\"period\">{escape(_plain(period_label))}</p></div><p class=\"generated\">{escape(_exported_at_label())}</p></header>"
        f"{'<div class=\"meta\">' + meta_items + '</div>' if meta_items else ''}"
        f"{''.join(section_html)}</body></html>"
    )


def export_sections(export_format_value, title, period_label, sections, filename, meta=None):
    selected_format = export_format(export_format_value)
    sections = _sections(sections)
    if selected_format == "pdf":
        if len(sections) == 1:
            section = sections[0]
            return export_table_pdf(title, period_label, section["headers"], section["rows"], _filename(filename, "pdf"))
        if title == "Uso de vehículos" and len(sections) == 2:
            return export_vehicle_usage_pdf(period_label, sections[0]["rows"], sections[1]["rows"], _filename(filename, "pdf"))
        section = sections[0]
        return export_table_pdf(title, period_label, section["headers"], section["rows"], _filename(filename, "pdf"))
    if selected_format == "xlsx":
        return _download(_xlsx_bytes(title, period_label, sections, meta), _filename(filename, "xlsx"), MIME_TYPES["xlsx"])
    if selected_format == "docx":
        return _download(_docx_bytes(title, period_label, sections, meta), _filename(filename, "docx"), MIME_TYPES["docx"])
    return HttpResponse(_print_html(title, period_label, sections, meta), content_type="text/html; charset=utf-8")


def export_table(export_format_value, title, period_label, headers, rows, filename, widths=None, meta=None):
    if export_format(export_format_value) == "pdf":
        return export_table_pdf(title, period_label, headers, rows, _filename(filename, "pdf"), widths=widths)
    return export_sections(
        export_format_value,
        title,
        period_label,
        [{"headers": headers, "rows": rows}],
        filename,
        meta=meta,
    )


def export_vehicle_usage(export_format_value, period_label, summary_rows, detail_rows, filename, meta=None):
    if export_format(export_format_value) == "pdf":
        return export_vehicle_usage_pdf(period_label, summary_rows, detail_rows, _filename(filename, "pdf"))
    return export_sections(
        export_format_value,
        "Uso de vehículos",
        period_label,
        [
            {"title": "Resumen por vehículo", "headers": ["Vehículo", "Obra / destino", "Viajes", "Kilometraje"], "rows": summary_rows},
            {
                "title": "Detalle de salidas",
                "headers": ["Fecha", "Salida", "Entrada", "Vehículo", "Remito", "Obra", "Chofer", "KM"],
                "rows": detail_rows,
            },
        ],
        filename,
        meta=meta,
    )
