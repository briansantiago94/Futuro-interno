from django.test import SimpleTestCase, RequestFactory
from .services.export_names import report_filename


class ExportNameTests(SimpleTestCase):
    def test_daily_and_range_use_report_period(self):
        request = RequestFactory().get('/')
        self.assertEqual(report_filename(request, 'Salidas', '21/11/2026', 'xlsx'), 'Reporte_Diario_Salidas_21-11-2026.xlsx')
        self.assertEqual(report_filename(request, 'Salidas', '21/11/2026 al 26/11/2026'), 'Reporte_Salidas_21-11-2026_al_26-11-2026.pdf')

    def test_active_labels_and_windows_safety(self):
        request = RequestFactory().get('/', {'driver': 'José: A/B*?', 'worksite': 'Canning'})
        filename = report_filename(request, 'Salidas', 'Noviembre 2026', 'xlsx')
        self.assertIn('Canning', filename)
        self.assertIn('Jose', filename)
        self.assertFalse(any(c in filename for c in '\\/:*?"<>|'))
        self.assertLessEqual(len(filename), 190)

    def test_invalid_raw_date_does_not_replace_validated_period(self):
        request = RequestFactory().get('/', {'date_from': 'fecha incorrecta'})
        self.assertIn('Noviembre_2026', report_filename(request, 'Salidas', 'Noviembre 2026'))
