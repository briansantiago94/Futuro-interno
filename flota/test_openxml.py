from io import BytesIO
from zipfile import ZipFile
from xml.etree.ElementTree import fromstring
from django.test import SimpleTestCase
from .excel_import import cell_value
from .spreadsheet_preview import _cell_value, _first_sheet
from .openxml import workbook_sheets, read_shared_strings

class OpenXMLTests(SimpleTestCase):
    def test_import_and_preview_keep_their_display_policies(self):
        for xml, imported, preview in [
            ('<c t="inlineStr"><is><r><t>Uno</t></r><r><t>Dos</t></r></is></c>', 'UnoDos', 'UnoDos'),
            ('<c t="s"><v>0</v></c>', 'Texto', 'Texto'),
            ('<c t="s"><v>99</v></c>', '99', '99'),
            ('<c t="b"><v>1</v></c>', '1', 'Si'),
            ('<c t="b"><v>0</v></c>', '0', 'No'),
            ('<c><f>1+2</f></c>', '', '=1+2'),
            ('<c><f>1+2</f><v>3</v></c>', '3', '3'),
            ('<c/>', '', ''),
        ]:
            with self.subTest(xml=xml):
                cell = fromstring(xml)
                self.assertEqual(cell_value(cell, ['Texto']), imported)
                self.assertEqual(_cell_value(cell, ['Texto']), preview)

    def test_sheet_resolution_is_shared(self):
        stream = BytesIO()
        with ZipFile(stream, 'w') as archive:
            archive.writestr('xl/workbook.xml', '<workbook xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Uno" r:id="r1"/><sheet name="Dos" r:id="r2"/></sheets></workbook>')
            archive.writestr('xl/_rels/workbook.xml.rels', '<Relationships><Relationship Id="r1" Target="/xl/worksheets/uno.xml"/><Relationship Id="r2" Target="worksheets/dos.xml"/></Relationships>')
            archive.writestr('xl/sharedStrings.xml', '<sst><si><r><t>Uno</t></r><r><t>Dos</t></r></si></sst>')
        with ZipFile(stream) as archive:
            self.assertEqual(workbook_sheets(archive), [('Uno', 'xl/worksheets/uno.xml'), ('Dos', 'xl/worksheets/dos.xml')])
            self.assertEqual(_first_sheet(archive), ('xl/worksheets/uno.xml', 'Uno'))
            self.assertEqual(read_shared_strings(archive), ['UnoDos'])

    def test_preview_fallback_does_not_relax_import_validation(self):
        stream = BytesIO()
        with ZipFile(stream, 'w') as archive:
            archive.writestr('xl/worksheets/sheet1.xml', '<worksheet/>')
        with ZipFile(stream) as archive:
            self.assertEqual(_first_sheet(archive), ('xl/worksheets/sheet1.xml', 'Hoja 1'))
            self.assertEqual(read_shared_strings(archive), [])
            with self.assertRaises(KeyError):
                workbook_sheets(archive)
