from datetime import timedelta
from unittest.mock import patch

from django.http import HttpResponse
from django.test import TestCase
from django.utils import timezone

from . import test_isolation  # noqa: F401
from .forms import SupplierDeliveryForm, SupplierDeliveryEditForm, SupplierForm
from .models import AppUser, ConcreteDelivery, Supplier, SupplierDelivery, Vehicle, Movement


class SupplierWorkflowTests(TestCase):
    def setUp(self):
        self.user = AppUser.objects.create(name="Prueba proveedores", role=AppUser.ROLE_ADMIN, requires_password=False)
        self.client.post("/ingresar/", {"user_id": self.user.pk})
        self.data = {"supplier_name": "Corralón Norte", "remittance_number": "r-50", "merchandise": "Arena y cemento"}

    def test_free_and_recurrent_names_automatic_entry_optional_exit(self):
        Supplier.objects.create(name="Corralón Norte")
        before = timezone.now()
        for name in ("Corralón Norte", "Proveedor nuevo"):
            response = self.client.post("/proveedores/nueva-entrada/", dict(self.data, supplier_name=name))
            self.assertEqual(response.status_code, 302)
            delivery = SupplierDelivery.objects.get(supplier_name=name)
            self.assertGreaterEqual(delivery.entered_at, before)
            self.assertIsNone(delivery.exited_at)
            self.assertEqual(delivery.remittance_number, "R-50")
        self.assertEqual(ConcreteDelivery.objects.count(), 0)
        self.assertEqual(Supplier.objects.count(), 1)

    def test_edit_close_once_delete_and_validate_chronology(self):
        delivery = SupplierDelivery.objects.create(**self.data)
        invalid = SupplierDeliveryEditForm(dict(self.data, entered_at="2026-09-09T12:00", exited_at="2026-09-09T11:59"), instance=delivery)
        self.assertFalse(invalid.is_valid())
        self.assertIn("exited_at", invalid.errors)
        self.assertEqual(self.client.get(f"/proveedores/{delivery.pk}/cerrar/").status_code, 405)
        self.client.post(f"/proveedores/{delivery.pk}/cerrar/")
        delivery.refresh_from_db()
        exited = delivery.exited_at
        self.client.post(f"/proveedores/{delivery.pk}/cerrar/")
        delivery.refresh_from_db()
        self.assertEqual(delivery.exited_at, exited)
        response = self.client.post(f"/proveedores/{delivery.pk}/editar/", dict(self.data, merchandise="Piedra", entered_at="2026-09-09T10:00", exited_at=""))
        self.assertEqual(response.status_code, 302)
        delivery.refresh_from_db()
        self.assertEqual(delivery.merchandise, "Piedra")
        self.assertIsNone(delivery.exited_at)
        self.client.post(f"/proveedores/{delivery.pk}/eliminar/")
        self.assertFalse(SupplierDelivery.objects.exists())

    def test_catalog_suggestions_deduplicate_and_preserve_history(self):
        delivery = SupplierDelivery.objects.create(**self.data)
        SupplierDelivery.objects.create(**dict(self.data, supplier_name="corralón norte"))
        response = self.client.get("/configuracion/proveedores/")
        self.assertEqual(len(response.context["supplier_suggestions"]), 1)
        self.assertEqual(response.context["supplier_suggestions"][0]["count"], 2)
        self.assertEqual(response.context["supplier_suggestions"][0]["name"].casefold(), "corralón norte")
        self.client.post("/configuracion/proveedores/nuevo/", {"suggested_name": "Corralón Norte"})
        supplier = Supplier.objects.get()
        self.assertFalse(SupplierForm({"name": "  corralón   norte ", "active": True}).is_valid())
        self.assertEqual(self.client.get("/configuracion/proveedores/").context["supplier_suggestions"], [])
        self.client.post(f"/configuracion/proveedores/{supplier.pk}/activar/")
        self.assertNotIn("Corralón Norte", SupplierDeliveryForm().fields["supplier_name"].widget.attrs["data-suggestions"])
        self.client.post(f"/configuracion/proveedores/{supplier.pk}/eliminar/")
        delivery.refresh_from_db()
        self.assertEqual(delivery.supplier_name, "Corralón Norte")

    def test_screens_pdf_order_and_period(self):
        entered = timezone.now() - timedelta(days=1)
        first = SupplierDelivery.objects.create(**self.data, entered_at=entered)
        second = SupplierDelivery.objects.create(**dict(self.data, supplier_name="Segundo proveedor"))
        today = timezone.localdate()
        for path in ("/proveedores/", "/proveedores/historial/", "/proveedores/nueva-entrada/", f"/proveedores/{first.pk}/editar/", "/configuracion/proveedores/", "/configuracion/proveedores/nuevo/"):
            self.assertEqual(self.client.get(path).status_code, 200, path)
        with patch("flota.views.export_table_pdf", return_value=HttpResponse("PDF")) as export:
            self.client.get(f"/proveedores/exportar-pdf/?month=&year={today.year}")
            args = export.call_args.args
            self.assertEqual(args[2], ["Fecha", "Proveedor", "Remito", "Mercadería", "Entrada", "Salida"])
            self.assertEqual(args[3][0][1], second.supplier_name)
            self.assertEqual(args[3][1][1], first.supplier_name)
        response = self.client.get(f"/proveedores/exportar-pdf/?month=&year={today.year}")
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF"))
        response = self.client.get(f"/proveedores/historial/?month=&year={today.year - 1}")
        self.assertEqual(len(response.context["deliveries"]), 0)

    def test_operator_cannot_read_or_write_supplier_data(self):
        self.user.role = AppUser.ROLE_OPERATOR
        self.user.save()
        # Cambiar el rol invalida la sesión abierta: se vuelve a ingresar con el rol nuevo.
        self.client.post("/ingresar/", {"user_id": self.user.pk})
        for path in ("/proveedores/", "/proveedores/historial/", "/proveedores/exportar-pdf/", "/configuracion/proveedores/"):
            self.assertEqual(self.client.get(path).status_code, 403)
        self.assertEqual(self.client.post("/proveedores/nueva-entrada/", self.data).status_code, 403)
        self.assertFalse(SupplierDelivery.objects.exists())

    def test_close_does_not_create_exit_before_future_entry(self):
        delivery = SupplierDelivery.objects.create(**self.data, entered_at=timezone.now() + timedelta(hours=1))
        self.client.post(f"/proveedores/{delivery.pk}/cerrar/")
        delivery.refresh_from_db()
        self.assertIsNone(delivery.exited_at)

    def test_toll_load_saved_atomically_and_duplicate_does_not_overwrite(self):
        vehicle = Vehicle.objects.create(name="Camión prueba", tracks_mileage=False)
        movement = Movement.objects.create(vehicle=vehicle, driver_name="Chofer")
        path = f"/peajes/movimientos/{movement.pk}/marcar/"
        response = self.client.post(path, {"toll_load": "x" * 241}, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(response.status_code, 400)
        movement.refresh_from_db()
        self.assertFalse(movement.is_toll)
        self.client.post(path, {"toll_load": "  Dos palets  "})
        movement.refresh_from_db()
        self.assertTrue(movement.is_toll)
        self.assertEqual(movement.toll_load, "Dos palets")
        self.client.post(path, {"toll_load": "Otro valor"})
        movement.refresh_from_db()
        self.assertEqual(movement.toll_load, "Dos palets")
