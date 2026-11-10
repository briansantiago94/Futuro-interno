import importlib
from types import SimpleNamespace

from django.apps import apps
from django.db import connection
from django.test import TestCase

from . import test_isolation  # noqa: F401
from .models import AppUser, Supplier, SupplierDelivery, FrequentDriver, WorkSite, Vehicle, Movement, LoginAttempt


class UpgradePreservationTests(TestCase):
    def test_retired_reset_preserves_every_business_table(self):
        user = AppUser.objects.create(name="Usuario conservado", role="admin", photo="usuarios/foto.png")
        user.set_password("clave-prueba")
        user.save()
        supplier = Supplier.objects.create(name="Proveedor")
        SupplierDelivery.objects.create(supplier_name=supplier.name, remittance_number="R1", merchandise="Arena")
        FrequentDriver.objects.create(name="Chofer")
        WorkSite.objects.create(name="Obra")
        vehicle = Vehicle.objects.create(name="Camión")
        Movement.objects.create(vehicle=vehicle, driver_name="Chofer")
        LoginAttempt.objects.create(user=user, user_name=user.name)
        before = {
            model.__name__: list(model.objects.order_by("pk").values())
            for model in apps.get_app_config("flota").get_models()
        }
        migration = importlib.import_module("flota.migrations.0037_reset_data_keep_users")
        migration.reset_data_keep_users(apps, SimpleNamespace(connection=connection))
        for model in apps.get_app_config("flota").get_models():
            self.assertEqual(before[model.__name__], list(model.objects.order_by("pk").values()), model.__name__)
        user.refresh_from_db()
        self.assertTrue(user.check_password("clave-prueba"))

    def test_retired_historical_steps_cannot_clear_data(self):
        vehicle = Vehicle.objects.create(name="Camión")
        movement = Movement.objects.create(vehicle=vehicle, driver_name="Chofer")
        for name, function in (
            ("0027_repair_misparsed_attendance_ids", "repair_attendance_ids"),
            ("0031_repair_attendance_ids_by_longest_number", "repair_attendance_ids_by_longest_number"),
            ("0032_clear_operational_history", "clear_operational_history"),
        ):
            module = importlib.import_module("flota.migrations." + name)
            getattr(module, function)(apps, SimpleNamespace(connection=connection))
        self.assertTrue(Movement.objects.filter(pk=movement.pk).exists())
