from datetime import timedelta

from django.test import Client
from django.utils import timezone

from . import test_isolation  # noqa: F401
from .forms import DepartureForm, recalculate_vehicle_current_km
from .models import AppUser, Movement, Vehicle, VehicleKmAdjustment
from .tests import SeededCatalogTestCase


class VehicleKmAdjustmentTests(SeededCatalogTestCase):
    """Corregir el KM (u horas) de un vehículo sin registrar salida ni entrada."""

    def setUp(self):
        self.user = AppUser.objects.get(name="Kevin")
        self.user.requires_password = False
        self.user.save(update_fields=["requires_password"])
        self.client = Client()
        self.client.post("/ingresar/", {"user_id": self.user.pk})
        self.vehicle = Vehicle.objects.create(name="BOBCAT", identifier="KM0001", kind="maquina", tracks_mileage=True)
        Movement.objects.create(vehicle=self.vehicle, driver_name="Juan", departure_km=1000, return_km=1010,
                                departure_at=timezone.now() - timedelta(hours=5),
                                return_at=timezone.now() - timedelta(hours=4))
        recalculate_vehicle_current_km(self.vehicle)

    def adjust(self, km, note="uso interno"):
        return self.client.post(f"/vehiculos/{self.vehicle.pk}/km/editar/", {"km": km, "note": note})

    def test_adjustment_changes_current_km_without_a_movement(self):
        response = self.adjust(1250)
        self.assertEqual(response.status_code, 302)
        self.vehicle.refresh_from_db()
        self.assertEqual(self.vehicle.current_km, 1250)
        self.assertEqual(Movement.objects.filter(vehicle=self.vehicle).count(), 1)
        item = VehicleKmAdjustment.objects.get(vehicle=self.vehicle)
        self.assertEqual((item.previous_km, item.km, item.note, item.user_name), (1010, 1250, "uso interno", self.user.display_name))

    def test_next_departure_is_checked_against_the_corrected_value(self):
        self.adjust(1250)
        lower = DepartureForm(data={"vehicle": self.vehicle.pk, "driver_custom": "Juan Perez", "departure_km": 1200})
        self.assertFalse(lower.is_valid())
        self.assertIn("1250", str(lower.errors["departure_km"]))
        ok = DepartureForm(data={"vehicle": self.vehicle.pk, "driver_custom": "Juan Perez", "departure_km": 1260})
        self.assertTrue(ok.is_valid(), ok.errors)

    def test_can_lower_a_wrong_value(self):
        self.adjust(900, note="se cargó mal")
        self.vehicle.refresh_from_db()
        self.assertEqual(self.vehicle.current_km, 900)

    def test_correction_survives_recalculation_after_editing_trips(self):
        self.adjust(1250)
        recalculate_vehicle_current_km(self.vehicle)
        self.assertEqual(self.vehicle.current_km, 1250)
        # Un viaje posterior a la corrección vuelve a mandar.
        Movement.objects.create(vehicle=self.vehicle, driver_name="Juan", departure_km=1260, return_km=1300,
                                departure_at=timezone.now() + timedelta(minutes=1),
                                return_at=timezone.now() + timedelta(minutes=30))
        recalculate_vehicle_current_km(self.vehicle)
        self.assertEqual(self.vehicle.current_km, 1300)

    def test_blocked_while_the_vehicle_is_outside(self):
        Movement.objects.create(vehicle=self.vehicle, driver_name="Juan", departure_km=1010, departure_at=timezone.now())
        response = self.adjust(1500)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "está afuera")
        self.assertFalse(VehicleKmAdjustment.objects.exists())

    def test_menu_offers_it_only_for_odometer_vehicles_inside(self):
        estimated = Vehicle.objects.create(name="ESTIMADO", identifier="KM0002", tracks_mileage=True, uses_estimated_distance=True)
        page = self.client.get("/vehiculos/")
        self.assertContains(page, f"/vehiculos/{self.vehicle.pk}/km/editar/")
        self.assertNotContains(page, f"/vehiculos/{estimated.pk}/km/editar/")

    def test_garita_cannot_correct_km(self):
        garita = AppUser.objects.get(name="Garita")
        client = Client()
        client.post("/ingresar/", {"user_id": garita.pk, "password": "1573"})
        response = client.post(f"/vehiculos/{self.vehicle.pk}/km/editar/", {"km": 5000})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(VehicleKmAdjustment.objects.exists())
