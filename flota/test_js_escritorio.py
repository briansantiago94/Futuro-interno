import re
import shutil
import subprocess
import unittest
from pathlib import Path

from django.test import TestCase

from . import test_isolation  # noqa: F401
from .models import AccessEntry, AppUser, Supplier, SupplierDelivery

PROJECT_ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
XHR = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}


@unittest.skipUnless(NODE, "Node no está instalado")
class DesktopRedirectTests(unittest.TestCase):
    def test_desktop_window_shows_the_published_web(self):
        script = PROJECT_ROOT / "desktop" / "scripts" / "test-web-shell.js"
        result = subprocess.run([NODE, str(script)], capture_output=True, text=True, timeout=60, cwd=script.parent.parent)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_sidebar_order_adapts_to_recent_use(self):
        script = PROJECT_ROOT / "desktop" / "scripts" / "test-nav-orden.js"
        result = subprocess.run([NODE, str(script)], capture_output=True, text=True, timeout=60, cwd=script.parent.parent)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_departure_km_script_handles_hidden_worksite(self):
        script = PROJECT_ROOT / "desktop" / "scripts" / "test-departure-km.js"
        result = subprocess.run([NODE, str(script)], capture_output=True, text=True, timeout=60, cwd=script.parent.parent)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class DesktopFetchContractTests(TestCase):
    """app.js envía cierres y altas sugeridas con fetch: Django redirige y el destino trae el aviso."""

    def setUp(self):
        self.admin = AppUser.objects.create(name="Admin escritorio", role=AppUser.ROLE_ADMIN, requires_password=False)
        self.client.post("/ingresar/", {"user_id": self.admin.pk})

    def test_access_close_redirects_to_the_list_with_its_message(self):
        entry = AccessEntry.objects.create(driver_name="Juan", vehicle_text="Flete del oeste")
        response = self.client.post(f"/accesos/{entry.pk}/salida/", {"next": "/accesos/?q=flete"}, **XHR)
        self.assertRedirects(response, "/accesos/?q=flete", fetch_redirect_response=False)
        entry.refresh_from_db()
        self.assertIsNotNone(entry.exited_at)
        page = self.client.get(response["Location"]).content.decode()
        self.assertIn('<main class="page', page)
        self.assertIn("Salida registrada para FLETE DEL OESTE.", page)

    def test_suggested_supplier_redirects_with_success_or_error(self):
        SupplierDelivery.objects.create(supplier_name="Corralón Norte", remittance_number="R-1", merchandise="Arena")
        for expected in ("Proveedor Corralón Norte agregado", "No se pudo agregar el proveedor sugerido"):
            with self.subTest(expected=expected):
                response = self.client.post("/configuracion/proveedores/nuevo/", {"suggested_name": "Corralón Norte"}, **XHR)
                self.assertRedirects(response, "/configuracion/proveedores/", fetch_redirect_response=False)
                self.assertIn(expected, self.client.get(response["Location"]).content.decode())
        self.assertEqual(Supplier.objects.filter(name="Corralón Norte").count(), 1)


class EntryDialogErrorTests(TestCase):
    """setupEntryMode arranca en modo externo si esa sección trae .errorlist y enfoca el campo marcado."""

    def setUp(self):
        self.admin = AppUser.objects.create(name="Admin entrada", role=AppUser.ROLE_ADMIN, requires_password=False)
        self.client.post("/ingresar/", {"user_id": self.admin.pk})

    def sections(self, data):
        response = self.client.post("/entradas/", {"action": "access_entry", **data})
        self.assertEqual(response.status_code, 200)
        page = response.content.decode()
        return tuple(
            re.search(rf'<section[^>]*data-entry-section="{name}".*?</section>', page, re.S).group(0) for name in ("own", "external")
        )

    def test_long_vehicle_marks_the_visible_field(self):
        own, external = self.sections({"vehicle_text": "x" * 300, "driver_custom": "Juan"})
        self.assertNotIn("errorlist", own)
        self.assertIn('class="errorlist"', external)
        self.assertRegex(external, r'<input type="text" name="vehicle_text"[^>]*aria-invalid="true"')
        self.assertFalse(AccessEntry.objects.exists())

    def test_missing_driver_error_sits_in_the_driver_field(self):
        _own, external = self.sections({"vehicle_text": "Flete del oeste", "driver_custom": ""})
        driver_field = re.search(r'<label class="field required">.*?</label>', external, re.S).group(0)
        self.assertIn('name="driver_custom"', driver_field)
        self.assertIn('class="errorlist"', driver_field)
