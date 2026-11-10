from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase
from django.utils import timezone

from . import test_isolation  # noqa: F401
from .forms import (
    MILEAGE_WARNING_DELTA,
    AccessEntryEditForm,
    ConcreteDeliveryEditForm,
    ConcreteDeliveryForm,
    DepartureForm,
    MovementEditForm,
    StaffMemberForm,
)
from .models import (
    AccessEntry, AppUser, AttendanceImport, ConcreteDelivery, Movement, SpreadsheetArchive, StaffMember, SupplierDelivery, Vehicle,
)
from .views import safe_next_url

KM_REQUIRED = "Este vehículo controla KM. Registrá el KM de salida."
KM_CONFIRM = "Confirmá este salto de kilometraje para guardar."


class AdminClientMixin:
    def setUp(self):
        self.admin = AppUser.objects.create(name="Admin integración", role=AppUser.ROLE_ADMIN, requires_password=False)
        self.client.post("/ingresar/", {"user_id": self.admin.pk})


class SafeNextUrlTests(TestCase):
    def next_url(self, value):
        return safe_next_url(RequestFactory().get("/", {"next": value}), "history")

    def test_accepts_local_paths_with_filters(self):
        self.assertEqual(self.next_url("/historial/?mes=3&anio=2026"), "/historial/?mes=3&anio=2026")

    def test_rejects_urls_that_the_browser_reads_as_another_site(self):
        for value in ["/\\example.com", "//example.com", "/\\/example.com", "/\t/example.com", "https://example.com", "javascript:alert(1)"]:
            with self.subTest(value=value):
                self.assertEqual(self.next_url(value), "/historial/")

    def test_back_links_never_point_outside_the_app(self):
        vehicle = Vehicle.objects.create(name="Integración", identifier="ZZ910AA", tracks_mileage=False)
        movement = Movement.objects.create(vehicle=vehicle, driver_name="Chofer", destination="Obra")
        admin = AppUser.objects.create(name="Admin next", role=AppUser.ROLE_ADMIN, requires_password=False)
        self.client.post("/ingresar/", {"user_id": admin.pk})
        response = self.client.get(f"/movimientos/{movement.pk}/editar/", {"next": "/\\example.com"})
        self.assertNotContains(response, "example.com")
        self.assertContains(response, 'href="/historial/"')


class DepartureMileageErrorTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.vehicle = Vehicle.objects.create(name="Camión KM", identifier="ZZ920BB", tracks_mileage=True, current_km=1000)

    def form(self, **extra):
        return DepartureForm(data={"vehicle": self.vehicle.pk, "driver_custom": "Chofer", "destination_custom": "Obra", **extra})

    def test_missing_km_is_reported_once(self):
        form = self.form()
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["departure_km"], [KM_REQUIRED])

    def test_mileage_jump_only_asks_for_confirmation(self):
        form = self.form(departure_km=1000 + MILEAGE_WARNING_DELTA + 1)
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["departure_km"], [KM_CONFIRM])
        confirmed = self.form(departure_km=1000 + MILEAGE_WARNING_DELTA + 1, confirm_mileage="1")
        self.assertTrue(confirmed.is_valid(), confirmed.errors)


class FormTextTests(TestCase):
    def test_driver_is_called_chofer_everywhere(self):
        vehicle = Vehicle.objects.create(name="Etiqueta", identifier="ZZ930CC", tracks_mileage=False)
        movement = Movement.objects.create(vehicle=vehicle, driver_name="Chofer", destination="Obra")
        entry = AccessEntry.objects.create(driver_name="Visita", vehicle_text="Camión externo")
        self.assertEqual(MovementEditForm(movement).fields["driver_name"].label, "Chofer")
        self.assertEqual(AccessEntryEditForm(instance=entry).fields["driver_name"].label, "Chofer")

    def test_staff_form_focuses_the_name_when_the_id_comes_from_the_clock(self):
        form = StaffMemberForm(initial={"dni": "402"})
        self.assertIn("autofocus", form.fields["full_name"].widget.attrs)
        self.assertNotIn("autofocus", form.fields["dni"].widget.attrs)
        self.assertEqual(form.fields["group"].empty_label, "Sin grupo")
        self.assertIn("autofocus", StaffMemberForm().fields["dni"].widget.attrs)

    def test_concrete_needs_a_positive_amount(self):
        for form_class in (ConcreteDeliveryForm, ConcreteDeliveryEditForm):
            for amount in ("0", "-5"):
                with self.subTest(form=form_class.__name__, amount=amount):
                    form = form_class(data={"remittance_number": "R-9", "cubic_meters": amount, "destination": "Obra",
                                            "entered_at": "2026-03-01T10:00"})
                    self.assertFalse(form.is_valid())
                    self.assertIn("mayor a 0", form.errors["cubic_meters"][0])


class IntegrationViewTests(AdminClientMixin, TestCase):
    def test_spreadsheet_upload_without_files_shows_the_error(self):
        response = self.client.post("/excel/subir/", {"period_month": "", "period_year": "", "notes": ""})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Este campo es obligatorio.")
        self.assertEqual(SpreadsheetArchive.objects.count(), 0)

    def test_concrete_dashboard_counts_distinct_worksites(self):
        for number, destination in (("R-1", "Obra A"), ("R-2", "Obra A"), ("R-3", "Obra B")):
            ConcreteDelivery.objects.create(remittance_number=number, cubic_meters="5", destination=destination)
        response = self.client.get("/hormigon/")
        self.assertEqual(response.context["summary"]["entries"], 3)
        self.assertEqual(response.context["summary"]["worksites"], 2)
        self.assertNotIn("remittances", response.context["summary"])
        self.assertContains(response, "Obras abastecidas")

    def test_attendance_upload_warns_about_ids_without_name(self):
        response = self.client.post(
            "/asistencia/importar/",
            {"file": SimpleUploadedFile("fichadas.dat", b"999 13/08/2026 06:12\n999 13/08/2026 16:03\n")},
            follow=True,
        )
        self.assertContains(response, "Hay 1 ID del fichador sin nombre. Poneles nombre desde Asistencia o Personal.")

    def test_deleting_an_import_returns_to_the_imports_list(self):
        StaffMember.objects.create(dni="12345678", full_name="Juan Perez")
        self.client.post(
            "/asistencia/importar/",
            {"file": SimpleUploadedFile("fichadas.dat", b"12345678 13/08/2026 06:12\n")},
        )
        attendance_import = AttendanceImport.objects.get()
        response = self.client.post(f"/asistencia/cargas/{attendance_import.pk}/eliminar/")
        self.assertRedirects(response, "/asistencia/cargas/", fetch_redirect_response=False)

    def test_histories_use_the_same_year_selector(self):
        for url in ("/historial/", "/accesos/", "/historial-completo/"):
            with self.subTest(url=url):
                response = self.client.get(url, {"year": "2003"})
                self.assertContains(response, '<option value="">Todos los años</option>', html=True)
                self.assertContains(response, '<option value="2003" selected>2003</option>', html=True)

    def test_concrete_and_supplier_histories_summarize_the_period(self):
        now = timezone.now()
        ConcreteDelivery.objects.create(remittance_number="R-1", cubic_meters="5", destination="Obra A", exited_at=now)
        ConcreteDelivery.objects.create(remittance_number="R-2", cubic_meters="2.5", destination="Obra B")
        SupplierDelivery.objects.create(supplier_name="Corralón", remittance_number="P-1", merchandise="Arena")
        response = self.client.get("/hormigon/historial/")
        self.assertContains(response, "2 ingresos · 7,50 m³ · 1 sin salida")
        response = self.client.get("/proveedores/historial/")
        self.assertContains(response, "1 ingreso · 1 sin salida")
