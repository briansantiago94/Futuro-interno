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
        self.assertIn("Ver resumen", page)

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
