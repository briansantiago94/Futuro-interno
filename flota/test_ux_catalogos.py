from django.core.files.uploadedfile import SimpleUploadedFile
from django.template import engines
from django.test import TestCase

from . import test_isolation  # noqa: F401
from .models import AppUser, ConcreteDelivery, FrequentDriver, Supplier, SupplierDelivery, Vehicle, WorkSite

AREA_TEMPLATES = (
    "catalog_form", "catalog_list", "vehicle_form", "vehicle_list", "concrete_dashboard", "concrete_form",
    "concrete_history", "supplier_catalog", "supplier_catalog_form", "supplier_dashboard", "supplier_form",
    "supplier_history", "user_form", "user_list", "user_photo_form", "password_change", "login",
    "access_denied", "desktop_admin",
)
# PNG de 1×1 px.
PIXEL = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d4944415478da63f8ffff3f0005fe02fea7d6a4a50000000049454e44ae426082"
)


class CatalogosAdminUxTests(TestCase):
    def setUp(self):
        self.admin = AppUser.objects.create(name="Admin UX", role=AppUser.ROLE_ADMIN, requires_password=False)
        self.client.post("/ingresar/", {"user_id": self.admin.pk})

    def test_templates_sin_estilos_ni_manejadores_en_linea(self):
        for name in AREA_TEMPLATES:
            with self.subTest(template=name):
                path = engines["django"].engine.find_template(f"flota/{name}.html")[0].origin.name
                source = open(path, encoding="utf-8").read()
                for fragment in ('style="', "<style", "onclick=", "onsubmit=", "confirm("):
                    self.assertNotIn(fragment, source)

    def test_tableros_filtran_el_resumen_y_exportan_con_el_mismo_periodo(self):
        ConcreteDelivery.objects.create(remittance_number="R-1", cubic_meters="5", destination="Obra A")
        SupplierDelivery.objects.create(supplier_name="Corralón", remittance_number="P-1", merchandise="Arena")
        for path, export in (("/hormigon/", "/hormigon/exportar-pdf/"), ("/proveedores/", "/proveedores/exportar-pdf/")):
            with self.subTest(path=path):
                response = self.client.get(path, {"month": "", "year": "2025"})
                self.assertContains(response, "Resumen · Todos los meses de 2025")
                self.assertContains(response, '<form method="get" class="filter-form">')
                self.assertContains(response, f'href="{export}?month=&amp;year=2025" data-sync-query')

    def test_acciones_destructivas_piden_confirmacion(self):
        driver = FrequentDriver.objects.create(name="Chofer UX")
        worksite = WorkSite.objects.create(name="Obra UX")
        vehicle = Vehicle.objects.create(name="Camioneta UX", identifier="UX001")
        supplier = Supplier.objects.create(name="Proveedor UX")
        delivery = ConcreteDelivery.objects.create(remittance_number="R-UX", cubic_meters="3", destination="Obra UX")
        self.admin.set_password("Clave-UX-2847")
        self.admin.requires_password = True
        self.admin.save()
        # Cambiar la contraseña invalida la sesión abierta: se vuelve a ingresar.
        self.client.post("/ingresar/", {"user_id": self.admin.pk, "password": "Clave-UX-2847"})
        checks = (
            ("/choferes-obras/", f'action="/choferes/{driver.pk}/eliminar/" data-confirm='),
            ("/choferes-obras/", f'action="/obras/{worksite.pk}/eliminar/" data-confirm='),
            ("/vehiculos/", f'action="/vehiculos/{vehicle.pk}/eliminar/" data-confirm='),
            ("/configuracion/proveedores/", f'action="/configuracion/proveedores/{supplier.pk}/eliminar/" data-confirm='),
            ("/hormigon/", f'action="/hormigon/{delivery.pk}/eliminar/" data-confirm='),
            ("/usuarios/", f'action="/usuarios/{self.admin.pk}/clave/" data-confirm='),
        )
        for path, fragment in checks:
            with self.subTest(path=path, fragment=fragment):
                self.assertContains(self.client.get(path), fragment)
        backup = self.client.get("/configuracion/exportar-base/")
        self.assertContains(backup, 'data-confirm-title="¿Limpiar el historial operativo?"')
        self.assertContains(backup, 'pattern="BORRAR TODO"')

    def test_foto_propia_se_carga_y_se_quita_con_el_formulario_de_la_plantilla(self):
        response = self.client.get("/mi-usuario/foto/")
        self.assertContains(response, 'type="file" name="photo" id="id_photo"')
        self.assertNotContains(response, 'name="photo-clear"')

        self.client.post("/mi-usuario/foto/", {"photo": SimpleUploadedFile("yo.png", PIXEL, content_type="image/png")})
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.photo)
        self.assertContains(self.client.get("/mi-usuario/foto/"), 'name="photo-clear" id="photo-clear_id"')

        self.client.post("/mi-usuario/foto/", {"photo-clear": "on"})
        self.admin.refresh_from_db()
        self.assertFalse(self.admin.photo)

    def test_formulario_de_usuario_agrupa_campos_y_muestra_errores(self):
        response = self.client.post("/usuarios/nuevo/", {"name": "", "role": "", "requires_password": "on"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<h2>Ingreso</h2>")
        self.assertContains(response, 'id="id_password_error"')
        self.assertContains(response, 'name="permission_selection"')
