from datetime import timedelta
from unittest.mock import patch

from django.test import modify_settings
from django.utils import timezone

from . import test_isolation  # noqa: F401
from .forms import DepartureForm, EntryCloseForm
from .models import AppUser, FrequentDriver, Movement, Vehicle
from .tests import SeededCatalogTestCase


@modify_settings(MIDDLEWARE={"remove": ["flota.middleware.DatabaseSafetyMiddleware"]})
class TrashMarkTests(SeededCatalogTestCase):
    """Marca "Con basura": se elige al salir o al entrar, se filtra y se exporta."""

    def setUp(self):
        self.vehicle = Vehicle.objects.create(name="CAMION", identifier="CB000CB", tracks_mileage=True, current_km=500)
        self.driver = FrequentDriver.objects.create(name="Chofer Basura Prueba")

    def login_admin(self):
        user = AppUser.objects.get(name="Kevin")
        user.requires_password = False
        user.save(update_fields=["requires_password"])
        self.assertEqual(self.client.post("/ingresar/", {"user_id": user.pk}).status_code, 302)

    def test_departure_saves_trash_mark(self):
        form = DepartureForm(data={"vehicle": self.vehicle.pk, "driver_choice": self.driver.pk, "departure_km": "500", "has_trash": "on"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.save().has_trash)

    def test_departure_without_mark_is_not_trash(self):
        form = DepartureForm(data={"vehicle": self.vehicle.pk, "driver_choice": self.driver.pk, "departure_km": "500"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertFalse(form.save().has_trash)

    def test_entry_can_mark_trash_on_return(self):
        movement = Movement.objects.create(vehicle=self.vehicle, driver_name="Rudi", departure_km=500,
                                           departure_at=timezone.now() - timedelta(hours=2))
        form = EntryCloseForm(movement, data={"return_km": "530", "has_trash": "on"})
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        movement.refresh_from_db()
        self.assertTrue(movement.has_trash)

    def test_entry_keeps_mark_chosen_on_departure(self):
        movement = Movement.objects.create(vehicle=self.vehicle, driver_name="Rudi", departure_km=500, has_trash=True,
                                           departure_at=timezone.now() - timedelta(hours=2))
        form = EntryCloseForm(movement)
        self.assertTrue(form.initial["has_trash"])

    def test_history_filter_and_export_only_include_trash(self):
        self.login_admin()
        now = timezone.now()
        Movement.objects.create(vehicle=self.vehicle, driver_name="Con Basura", has_trash=True,
                                departure_at=now - timedelta(hours=3), return_at=now - timedelta(hours=2))
        Movement.objects.create(vehicle=self.vehicle, driver_name="Sin Basura",
                                departure_at=now - timedelta(hours=1), return_at=now)

        page = self.client.get("/historial-completo/?basura=1").content.decode()
        self.assertIn("Con Basura", page)
        self.assertNotIn("Sin Basura", page)

        with patch("flota.views.export_table") as export_table:
            export_table.return_value = __import__("django.http", fromlist=["HttpResponse"]).HttpResponse("ok")
            self.client.get("/historial-completo/exportar/?basura=1&format=xlsx")
        args = export_table.call_args.args
        title, headers, rows = args[1], args[3], args[4]
        self.assertEqual(title, "Viajes con basura")
        self.assertIn("Basura", headers)
        self.assertEqual([row[2] for row in rows], ["Con Basura"])
        self.assertEqual(rows[0][headers.index("Basura")], "Sí")
