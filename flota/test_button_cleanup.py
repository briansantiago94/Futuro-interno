from django.test import modify_settings
from django.utils import timezone

from . import test_isolation  # noqa: F401
from .models import AppUser, Supplier
from .tests import SeededCatalogTestCase


@modify_settings(MIDDLEWARE={"remove": ["flota.middleware.DatabaseSafetyMiddleware"]})
class ButtonCleanupTests(SeededCatalogTestCase):
    """Botones repetidos fuera, menú de proveedores solo si se usa, confirmación en cambios de un toque."""

    def setUp(self):
        user = AppUser.objects.get(name="Kevin")
        user.requires_password = False
        user.save(update_fields=["requires_password"])
        self.client.post("/ingresar/", {"user_id": user.pk})

    def test_reports_dashboard_has_no_duplicate_header_buttons(self):
        page = self.client.get("/reportes/").content.decode()
        self.assertNotIn("Resumen del mes actual", page)
        self.assertIn("Ver en pantalla", page)

    def test_current_month_button_only_outside_current_month(self):
        today = timezone.localdate()
        current = self.client.get(f"/reportes/mensual/?year={today.year}&month={today.month}").content.decode()
        self.assertNotIn(">Mes actual</a>", current)
        other_month = 1 if today.month != 1 else 2
        other = self.client.get(f"/reportes/mensual/?year={today.year}&month={other_month}").content.decode()
        self.assertIn(">Mes actual</a>", other)

    def test_concrete_dashboard_has_single_history_link(self):
        page = self.client.get("/hormigon/").content.decode()
        self.assertNotIn("Ver histórico completo", page)
        self.assertIn(">Histórico</a>", page)

    def test_supplier_menu_appears_only_when_used(self):
        self.assertNotIn("Entregas de proveedores", self.client.get("/").content.decode())
        Supplier.objects.create(name="Proveedor de prueba")
        self.assertIn("Entregas de proveedores", self.client.get("/").content.decode())

    def test_one_tap_catalog_toggles_ask_for_confirmation(self):
        vehicles = self.client.get("/vehiculos/").content.decode()
        self.assertIn("¿Cambiar el control de KM de", vehicles)
        self.assertIn("Inactivar", vehicles)
        catalogs = self.client.get("/choferes-obras/").content.decode()
        self.assertIn("data-confirm-title=\"¿Inactivar", catalogs)


@modify_settings(MIDDLEWARE={"remove": ["flota.middleware.DatabaseSafetyMiddleware"]})
class UnifiedVehicleReportTests(SeededCatalogTestCase):
    """Un solo formulario de reportes de vehículos: ver en pantalla o exportar con los mismos filtros."""

    def setUp(self):
        user = AppUser.objects.get(name="Kevin")
        user.requires_password = False
        user.save(update_fields=["requires_password"])
        self.client.post("/ingresar/", {"user_id": user.pk})

    def test_dashboard_has_single_filter_form(self):
        page = self.client.get("/reportes/").content.decode()
        self.assertEqual(page.count('name="vehicle"'), 1)
        self.assertIn("Ver en pantalla", page)
        self.assertNotIn("Resumen por vehículo", page)

    def test_screen_view_redirects_to_monthly_and_yearly_summary(self):
        monthly = self.client.get("/reportes/?view=1&period=monthly&month=3&year=2026&vehicle=")
        self.assertRedirects(monthly, "/reportes/mensual/?year=2026&month=3", fetch_redirect_response=False)
        yearly = self.client.get("/reportes/?view=1&period=yearly&year=2026&vehicle=")
        self.assertRedirects(yearly, "/reportes/anual/?year=2026", fetch_redirect_response=False)

    def test_yearly_export_covers_whole_year(self):
        from django.test import RequestFactory
        from .reports import period_from_request
        kind, _date, start, end, label = period_from_request(RequestFactory().get("/", {"period": "yearly", "year": "2025", "month": "4"}))
        self.assertEqual(label, "Todos los meses de 2025")
        self.assertEqual((timezone.localtime(start).month, timezone.localtime(end).year), (1, 2026))

    def test_export_filters_vehicle_in_database(self):
        response = self.client.get("/reportes/vehiculos/exportar-pdf/?period=monthly&month=1&year=2026&vehicle=999999&format=xlsx")
        self.assertEqual(response.status_code, 200)
